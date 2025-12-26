# Multi-Cloud Kubernetes Cost Monitoring

Monitoreo de costos multi-cloud para Kubernetes: **AWS EKS** (Kubecost) + **Huawei Cloud CCE** (Cost Exporter) en Grafana local.

## Arquitectura

```
                              GRAFANA (localhost:3000)
                    ┌─────────────────────────────────────┐
                    │  Dashboard AWS    Dashboard Huawei  │
                    └────────┬─────────────────┬──────────┘
                             │                 │
              ┌──────────────┴──┐        ┌─────┴────────────────┐
              │    AWS EKS      │        │   Huawei Cloud CCE   │
              │                 │        │                      │
              │  ┌───────────┐  │        │  ┌────────────────┐  │
              │  │ Kubecost  │  │        │  │  Prometheus    │  │
              │  │  :9090    │  │        │  │   :30090       │  │
              │  └───────────┘  │        │  └───────┬────────┘  │
              │                 │        │          │           │
              └─────────────────┘        │  ┌───────┴────────┐  │
                                         │  │  Pushgateway   │  │
                                         │  │    :9091       │  │
                                         │  └───────┬────────┘  │
                                         │          │           │
                                         │  ┌───────┴────────┐  │
                                         │  │ Cost Exporter  │  │
                                         │  │  (CronJob 8AM) │  │
                                         │  └───────┬────────┘  │
                                         │          │           │
                                         └──────────│───────────┘
                                                    │
                                         ┌──────────┴───────────┐
                                         │     Huawei OBS       │
                                         │  (billing-export.zip)│
                                         └──────────────────────┘
```

## Estructura del Proyecto

```
kubecost-grafana/
├── README.md                    # Este archivo
├── SETUP.md                     # Guía de instalación paso a paso
├── .gitignore                   # Archivos ignorados por Git
├── aws-eks/
│   └── dashboard-kubecost-simple.json  # Dashboard Grafana para AWS
└── huawei-cloud/
    ├── cost-exporter/
    │   └── cost_exporter.py     # Script Python del exporter
    ├── cost-exporter-deployment.yaml   # CronJob + Secret + ConfigMap
    ├── pushgateway-deployment.yaml     # Pushgateway para métricas
    ├── prometheus-scrape-config.yaml   # ServiceMonitor
    └── dashboard-huawei-simple.json    # Dashboard Grafana para Huawei
```

## Componentes

| Componente | Ubicación | Puerto | Descripción |
|------------|-----------|--------|-------------|
| Grafana | Local (Docker) | 3000 | Dashboards de visualización |
| Kubecost | AWS EKS | 9090 | Métricas de costos AWS |
| Prometheus | Huawei CCE | 30090 | Métricas del cluster CCE |
| Pushgateway | Huawei CCE | 9091 | Recibe métricas del Cost Exporter |
| Cost Exporter | Huawei CCE | - | CronJob diario (8:00 AM) |

## Métricas Expuestas

### Huawei Cloud (Cost Exporter)

```promql
# Costo total diario
huawei_cloud_daily_cost_total{bill_date="20251225T103108Z"}

# Costo por servicio y región
huawei_cloud_cost_total{service_name="Cloud Container Engine (CCE)", region="LA-Santiago"}

# Recursos por servicio
huawei_cloud_resource_count{service_name="Elastic Cloud Server (ECS)", region="LA-Santiago"}
```

### AWS EKS (Kubecost)

```promql
kubecost_cluster_management_cost
kubecost_pod_allocation_cost
container_cpu_usage_seconds_total
container_memory_working_set_bytes
```

## Despliegue Rápido

Ver [SETUP.md](SETUP.md) para instrucciones detalladas.

```bash
# 1. Grafana local (WSL2)
docker run -d --name=grafana -p 3000:3000 grafana/grafana:latest

# 2. Huawei CCE - Desplegar componentes
kubectl apply -f huawei-cloud/pushgateway-deployment.yaml
kubectl apply -f huawei-cloud/cost-exporter-deployment.yaml
kubectl apply -f huawei-cloud/prometheus-scrape-config.yaml

# 3. Crear ConfigMap con el script
kubectl create configmap cost-exporter-script \
  --from-file=cost_exporter.py=huawei-cloud/cost-exporter/cost_exporter.py \
  -n cost-exporter

# 4. Ejecutar manualmente (prueba)
kubectl create job --from=cronjob/cost-exporter cost-exporter-test -n cost-exporter
```

## Configuración de Data Sources en Grafana

| Data Source | URL |
|-------------|-----|
| Kubecost (AWS) | `http://host.docker.internal:9090` (via port-forward) |
| Huawei-CCE | `http://<PROMETHEUS-IP>:30090` |

---

**Fecha:** Diciembre 2025
