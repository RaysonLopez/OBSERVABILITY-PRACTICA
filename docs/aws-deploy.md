# Fase 2 — Despliegue en AWS (EC2 + Docker Compose)

El mismo `docker-compose.yml` verificado en local se despliega en una instancia EC2. Tiempo estimado: 15–25 min.

## 1. Crear la instancia EC2

- AMI: **Ubuntu Server 24.04 LTS**, tipo **t3.micro** (capa gratuita) o t2.micro.
- Par de llaves SSH (descarga el `.pem` y guárdalo seguro; no lo subas a Git).
- **Security Group** `fintech-sre-sg` con reglas de entrada **acotadas** (nada de `0.0.0.0/0` en servicios):

| Puerto | Protocolo | Origen | Para qué |
|---|---|---|---|
| 22 | TCP | Mi IP | SSH |
| 8001 | TCP | Mi IP | auth-service |
| 8002 | TCP | Mi IP | api-service |
| 9090 | TCP | Mi IP | Prometheus (consultas manuales) |
| 3000 | TCP | Mi IP | Grafana |

> Si el profesor evaluará desde otra IP, añade temporalmente su IP o abre el 3000 solo durante la defensa y ciérralo después. En producción se antepone un balanceador/ALB con HTTPS y un reverse proxy; aquí basta la restricción por IP.

## 2. Instalar Docker en la instancia

```bash
ssh -i tu-llave.pem ubuntu@<IP_PUBLICA>
sudo apt-get update -y && sudo apt-get install -y git
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker ubuntu && newgrp docker   # o cierra y abre sesión
docker compose version
```

## 3. Desplegar la aplicación

```bash
git clone <URL-DE-TU-REPOSITORIO> observability
cd observability
cp .env.example .env
nano .env        # ADMIN_PASSWORD, CLIENTE_PASSWORD, GF_SECURITY_ADMIN_PASSWORD, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID
docker compose --profile observability up -d --build
docker compose ps
curl -s http://localhost:8001/health
curl -s http://localhost:8002/health
```

La llave RSA de RS256 se genera sola en `./keys` en el primer arranque (persístela; si la borras, los tokens vigentes se invalidan, igual que al rotar una llave en Cognito).

## 4. Verificar observabilidad

- Desde tu máquina: `http://<IP_PUBLICA>:3000` → login Grafana → Dashboard *Fintech* (la carpeta y el dashboard se aprovisionan solos).
- Prometheus: `http://<IP_PUBLICA>:9090/targets` → ambos targets `up`.

## 5. Telegram

```bash
python3 scripts/setup_grafana_alerting.py --test   # lee TELEGRAM_* de .env
./scripts/simulate_incidents.sh all
```

(En la instancia, `python3` viene con Ubuntu; el script solo usa la biblioteca estándar.) Revisa el grupo de Telegram y Grafana → Alert instances. Detalle del bot: [grafana-telegram.md](grafana-telegram.md).

## 6. Comando alternativo con AWS CLI (crear SG e instancia)

```bash
aws ec2 create-security-group --group-name fintech-sre-sg --description "Fintech SRE"
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 22   --cidr <TU-IP>/32
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 3000 --cidr <TU-IP>/32
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 8001 --cidr <TU-IP>/32
aws ec2 authorize-security-group-ingress --group-id <sg-id> --protocol tcp --port 8002 --cidr <TU-IP>/32
aws ec2 run-instances --image-id ami-0<ubuntu-24.04-en-tu-region> --instance-type t3.micro \
  --key-name <tu-llave> --security-group-ids <sg-id> --tag-specifications 'ResourceType=instance,Tags=[{Key=Name,Value=fintech-sre}]'
```

## 7. Apagado / limpieza (evitar costos)

```bash
docker compose --profile observability down     # en la instancia
# y detén/termina la instancia EC2 desde la consola AWS
```

## Alternativas aceptadas por el enunciado

- **Amazon Managed Grafana + CloudWatch**: los servicios ya emiten `/metrics` (Prometheus) y logs estructurados por stderr que CloudWatch puede recoger con el agente; el datasource de CloudWatch requiere el plugin y un rol IAM con `cloudwatch:GetMetric*`. El stack actual (Prometheus + Grafana OSS en EC2) cubre el mismo requisito de visualización/métricas.
- **Opción B (Cognito)**: no implementada; se eligió la **Opción A** (servicio propio). La validación por JWKS de api-service es la misma que se haría contra el JWKS de un User Pool de Cognito.
