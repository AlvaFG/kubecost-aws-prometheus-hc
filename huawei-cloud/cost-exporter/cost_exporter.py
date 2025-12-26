#!/usr/bin/env python3
"""
Huawei Cloud Cost Exporter
Lee CSVs de costos desde OBS y los expone como métricas de Prometheus via Pushgateway
"""

import os
import csv
import time
import logging
import zipfile
from datetime import datetime, timedelta
from io import StringIO, BytesIO

from obs import ObsClient
from prometheus_client import CollectorRegistry, Gauge, push_to_gateway

# Configuración desde variables de entorno
OBS_ACCESS_KEY = os.environ.get('OBS_ACCESS_KEY', '')
OBS_SECRET_KEY = os.environ.get('OBS_SECRET_KEY', '')
OBS_ENDPOINT = os.environ.get('OBS_ENDPOINT', 'obs.la-south-2.myhuaweicloud.com')
OBS_BUCKET = os.environ.get('OBS_BUCKET', 'cost-reports-cce')
OBS_PREFIX = os.environ.get('OBS_PREFIX', 'billing/daily/')

PUSHGATEWAY_URL = os.environ.get('PUSHGATEWAY_URL', 'pushgateway.cost-exporter.svc.cluster.local:9091')
SCRAPE_INTERVAL = int(os.environ.get('SCRAPE_INTERVAL', '3600'))  # 1 hora por defecto

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def get_obs_client():
    """Crea cliente OBS"""
    return ObsClient(
        access_key_id=OBS_ACCESS_KEY,
        secret_access_key=OBS_SECRET_KEY,
        server=OBS_ENDPOINT
    )


def list_zip_files(obs_client, bucket, prefix):
    """Lista archivos ZIP en el bucket (Huawei exporta en formato ZIP)"""
    try:
        resp = obs_client.listObjects(bucket, prefix=prefix)
        if resp.status < 300:
            zip_files = [obj.key for obj in resp.body.contents if obj.key.endswith('.zip')]
            return sorted(zip_files, reverse=True)  # Más reciente primero
        else:
            logger.error(f"Error listando objetos: {resp.errorCode} - {resp.errorMessage}")
            return []
    except Exception as e:
        logger.error(f"Error conectando a OBS: {e}")
        return []


def download_and_extract_csv(obs_client, bucket, key):
    """Descarga un ZIP desde OBS y extrae el CSV de adentro"""
    try:
        logger.info(f"Descargando ZIP: {key}")
        resp = obs_client.getObject(bucket, key, loadStreamInMemory=True)
        if resp.status < 300:
            # Leer el ZIP en memoria
            zip_buffer = BytesIO(resp.body.buffer)
            with zipfile.ZipFile(zip_buffer, 'r') as zip_file:
                # Buscar el archivo CSV dentro del ZIP
                csv_files = [f for f in zip_file.namelist() if f.endswith('.csv')]
                if not csv_files:
                    logger.error("No se encontró CSV dentro del ZIP")
                    return None

                # Leer el primer CSV encontrado
                csv_filename = csv_files[0]
                logger.info(f"Extrayendo CSV: {csv_filename}")
                csv_content = zip_file.read(csv_filename).decode('utf-8')
                return csv_content
        else:
            logger.error(f"Error descargando {key}: {resp.errorCode}")
            return None
    except Exception as e:
        logger.error(f"Error descargando/extrayendo ZIP: {e}")
        return None


def parse_costs(csv_content):
    """
    Parsea el CSV de costos de Huawei Cloud en formato FOCUS
    Retorna dict con costos agrupados por servicio y región
    """
    costs = {}

    try:
        reader = csv.DictReader(StringIO(csv_content))

        for row in reader:
            # Columnas del formato FOCUS de Huawei Cloud
            service_name = row.get('ServiceName', 'Unknown')
            service_category = row.get('ServiceCategory', '')
            resource_type = row.get('ResourceType', '')
            region = row.get('RegionName', row.get('RegionId', 'Unknown'))
            resource_name = row.get('ResourceName', '')

            # Usar BilledCost o EffectiveCost
            amount_str = row.get('BilledCost', row.get('EffectiveCost', '0'))

            try:
                amount = float(amount_str.replace(',', '').replace('$', ''))
            except (ValueError, AttributeError):
                amount = 0.0

            # Agrupar por servicio y región
            key = (service_name, region)
            if key not in costs:
                costs[key] = {
                    'total': 0.0,
                    'count': 0,
                    'service_category': service_category,
                    'resources': set()
                }

            costs[key]['total'] += amount
            costs[key]['count'] += 1
            if resource_name:
                costs[key]['resources'].add(resource_name)

        return costs

    except Exception as e:
        logger.error(f"Error parseando CSV: {e}")
        return {}


def push_metrics(costs, bill_date):
    """Envía métricas al Pushgateway"""
    registry = CollectorRegistry()

    # Métrica principal de costos por servicio
    cost_gauge = Gauge(
        'huawei_cloud_cost_total',
        'Costo total por servicio en Huawei Cloud',
        ['service_name', 'service_category', 'region', 'bill_date'],
        registry=registry
    )

    # Contador de recursos por servicio
    resource_count = Gauge(
        'huawei_cloud_resource_count',
        'Cantidad de recursos por servicio',
        ['service_name', 'region'],
        registry=registry
    )

    # Costo total diario
    daily_total = Gauge(
        'huawei_cloud_daily_cost_total',
        'Costo total diario de Huawei Cloud',
        ['bill_date'],
        registry=registry
    )

    total_daily = 0.0

    for (service_name, region), data in costs.items():
        cost_gauge.labels(
            service_name=service_name,
            service_category=data.get('service_category', ''),
            region=region,
            bill_date=bill_date
        ).set(data['total'])

        resource_count.labels(
            service_name=service_name,
            region=region
        ).set(len(data['resources']))

        total_daily += data['total']

        logger.info(f"  {service_name} ({region}): ${data['total']:.2f} ({len(data['resources'])} recursos únicos)")

    daily_total.labels(bill_date=bill_date).set(total_daily)

    try:
        push_to_gateway(PUSHGATEWAY_URL, job='huawei_cost_exporter', registry=registry)
        logger.info(f"Métricas enviadas al Pushgateway. Total del día: ${total_daily:.2f}")
        return True
    except Exception as e:
        logger.error(f"Error enviando al Pushgateway: {e}")
        return False


def main():
    """Ejecución única - diseñado para CronJob de Kubernetes"""
    logger.info("Iniciando Huawei Cloud Cost Exporter")
    logger.info(f"OBS Bucket: {OBS_BUCKET}")
    logger.info(f"OBS Prefix: {OBS_PREFIX}")
    logger.info(f"Pushgateway: {PUSHGATEWAY_URL}")

    try:
        obs_client = get_obs_client()

        # Listar ZIPs disponibles (Huawei exporta en formato ZIP)
        zip_files = list_zip_files(obs_client, OBS_BUCKET, OBS_PREFIX)

        if not zip_files:
            logger.warning("No se encontraron archivos ZIP en OBS")
            obs_client.close()
            return 1

        logger.info(f"Encontrados {len(zip_files)} archivos ZIP")

        # Procesar el más reciente
        latest_zip = zip_files[0]
        logger.info(f"Procesando: {latest_zip}")

        # Extraer fecha del path (ej: .../202512/20251225T103108Z/...)
        path_parts = latest_zip.split('/')
        bill_date = path_parts[-2] if len(path_parts) >= 2 else datetime.now().strftime('%Y%m%d')

        csv_content = download_and_extract_csv(obs_client, OBS_BUCKET, latest_zip)

        if csv_content:
            costs = parse_costs(csv_content)

            if costs:
                push_metrics(costs, bill_date)
                logger.info("Ejecución completada exitosamente")
            else:
                logger.warning("No se pudieron extraer costos del CSV")
                obs_client.close()
                return 1
        else:
            logger.error("No se pudo descargar/extraer el ZIP")
            obs_client.close()
            return 1

        obs_client.close()
        return 0

    except Exception as e:
        logger.error(f"Error en la ejecución: {e}")
        return 1


if __name__ == '__main__':
    import sys
    sys.exit(main())
