# ChirpStack Deployment – CORIOTLAB

This repository contains the Docker Compose configuration required to deploy the **ChirpStack LoRaWAN Network Server (LNS)** infrastructure as part of the CORIOTLAB ecosystem.

## Overview

This project provides a containerized deployment of the complete LoRaWAN backend using Docker and Docker Compose.

The infrastructure includes:

- **ChirpStack** (LoRaWAN Network Server – LNS)
- **PostgreSQL** database
- **FastAPI service for LoRa devices**
- **FastAPI service for non-LoRa integrations**
- Supporting services required by ChirpStack (e.g., Redis if configured in compose)

The objective of this repository is to provide a reproducible and modular deployment for IoT infrastructure within CORIOTLAB.

---

## Requirements

This deployment requires Docker and Docker Compose.

### Install Docker (Ubuntu example)

```bash
sudo apt update
sudo apt install -y ca-certificates curl gnupg

sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
sudo chmod a+r /etc/apt/keyrings/docker.gpg

echo \
  "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu \
  $(. /etc/os-release && echo $VERSION_CODENAME) stable" | \
  sudo tee /etc/apt/sources.list.d/docker.list > /dev/null

sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
```

Verify installation:

```bash
docker --version
docker compose version
```

---

## Deployment

From the root directory of this repository:

```bash
docker compose up -d
```

This command will:

- Pull required container images
- Create Docker volumes
- Initialize PostgreSQL
- Start ChirpStack (LNS)
- Start FastAPI services for LoRa and non-LoRa integrations

To stop the infrastructure:

```bash
docker compose down
```

To stop and remove volumes (⚠ this deletes database data):

```bash
docker compose down -v
```

---

## Services Included

### 1. ChirpStack (LNS)

Provides the LoRaWAN Network Server responsible for:

- Device activation
- Uplink and downlink management
- Integration handling
- Gateway communication

Accessible via its configured web interface port.

---

### 2. PostgreSQL

Used as the main database for:

- ChirpStack metadata
- Device information
- Network configuration
- Application data storage

Persistent storage is managed via Docker volumes.

---

### 3. FastAPI – LoRa Service

Custom API service responsible for:

- Processing LoRa device data
- Integration with CORIOTLAB systems
- Data transformation and routing

---

### 4. FastAPI – Non-LoRa Service

Custom API service designed for:

- Handling non-LoRa IoT devices
- Supporting hybrid communication models
- Providing additional REST endpoints for integrations

---

## Access

After deployment, services are available at:

```
http://<server-ip>:<configured-port>
```

Check running containers:

```bash
docker compose ps
```

View logs:

```bash
docker compose logs -f
```

---

## Project Context

This repository is part of the **CORIOTLAB** IoT infrastructure, focused on distributed systems, LoRaWAN deployment, containerized services, and scalable DevOps architectures.

Developed by  
**Juan Carlos Morales**  
For **CORIOTLAB**
