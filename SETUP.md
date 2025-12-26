# Guía de Instalación

## Prerequisitos

- Docker instalado (WSL2 o Docker Desktop)
- kubectl configurado
- Acceso a AWS EKS y Huawei Cloud CCE

---

## 1. Grafana Local

### WSL2
```bash
# Crear directorio de datos
mkdir -p ~/grafana-data
sudo chown -R 472:472 ~/grafana-data

# Ejecutar Grafana
docker run -d \
  --name=grafana \
  -p 3000:3000 \
  -v ~/grafana-data:/var/lib/grafana \
  -e "GF_INSTALL_PLUGINS=grafana-piechart-panel" \
  --restart unless-stopped \
  grafana/grafana:latest
```

### Verificar
```bash
docker ps | grep grafana
# Acceder: http://localhost:3000 (admin/admin)
```

---

## 2. AWS EKS + Kubecost

### Conectar al cluster
```powershell
aws eks update-kubeconfig --region us-east-1 --name <cluster-name>
kubectl get nodes
```

### Port-forward a Kubecost
```powershell
kubectl port-forward -n kubecost svc/kubecost-cost-analyzer 9090:9090
```

---

## 3. Huawei Cloud CCE

### 3.1 Desplegar Pushgateway
```bash
kubectl apply -f huawei-cloud/pushgateway-deployment.yaml
```

### 3.2 Crear Secret y ConfigMap
```bash
# Crear namespace
kubectl create namespace cost-exporter

# Aplicar deployment (incluye Secret y ConfigMap)
kubectl apply -f huawei-cloud/cost-exporter-deployment.yaml
```

### 3.3 Crear ConfigMap con el script Python
```bash
kubectl create configmap cost-exporter-script \
  --from-file=cost_exporter.py=huawei-cloud/cost-exporter/cost_exporter.py \
  -n cost-exporter
```

### 3.4 Configurar ServiceMonitor (opcional)
```bash
kubectl apply -f huawei-cloud/prometheus-scrape-config.yaml
```

### 3.5 Verificar CronJob
```bash
kubectl get cronjob -n cost-exporter
# NAME            SCHEDULE    SUSPEND   ACTIVE
# cost-exporter   0 8 * * *   False     0
```

### 3.6 Ejecutar manualmente (prueba)
```bash
kubectl create job --from=cronjob/cost-exporter cost-exporter-test -n cost-exporter
kubectl logs -n cost-exporter -l job-name=cost-exporter-test -c cost-exporter
```

---

## 4. Configurar Grafana

### Data Sources

1. **Kubecost (AWS)**
   - URL: `http://host.docker.internal:9090`
   - Access: Server

2. **Huawei-CCE**
   - URL: `http://<PROMETHEUS-IP>:30090`
   - Access: Server

### Importar Dashboards

1. **AWS**: Importar dashboard ID `8670`
2. **Huawei**: Importar `huawei-cloud/dashboard-huawei-simple.json`

---

## Troubleshooting

### Cost Exporter no encuentra archivos
```bash
# Verificar conexión a OBS
kubectl logs -n cost-exporter -l job-name=cost-exporter-test -c cost-exporter
```

### Pushgateway no recibe métricas
```bash
# Verificar servicio
kubectl get svc -n cost-exporter
curl http://pushgateway.cost-exporter.svc.cluster.local:9091/metrics
```

### Grafana no conecta a Prometheus
```bash
# Verificar NodePort
kubectl get svc -n monitoring
# Verificar firewall permite puerto 30090
```

---

## Credenciales

### Huawei OBS
Editar `huawei-cloud/cost-exporter-deployment.yaml` y reemplazar:

```yaml
# Secret - Credenciales IAM de Huawei Cloud
access_key: "<TU_HUAWEI_ACCESS_KEY>"      # Obtener de IAM > Usuarios > Security Credentials
secret_key: "<TU_HUAWEI_SECRET_KEY>"      # Obtener de IAM > Usuarios > Security Credentials

# ConfigMap - Configuración del bucket OBS
OBS_ENDPOINT: "<TU_OBS_ENDPOINT>"         # ej: obs.la-south-2.myhuaweicloud.com
OBS_BUCKET: "<TU_BUCKET_NAME>"            # Nombre del bucket de billing exports
OBS_PREFIX: "<TU_PREFIX_PATH>/"           # Path dentro del bucket
```

### AWS
```bash
aws configure
# Access Key ID: <TU_AWS_ACCESS_KEY>
# Secret Access Key: <TU_AWS_SECRET_KEY>
# Region: <TU_REGION>  (ej: us-east-1)
```

---

## Comandos Útiles

```bash
# Ver logs del CronJob
kubectl logs -n cost-exporter -l app=cost-exporter --tail=100

# Forzar ejecución
kubectl create job --from=cronjob/cost-exporter manual-run -n cost-exporter

# Ver métricas en Pushgateway
kubectl port-forward -n cost-exporter svc/pushgateway 9091:9091
# Abrir http://localhost:9091/metrics

# Reiniciar Grafana
docker restart grafana
```
