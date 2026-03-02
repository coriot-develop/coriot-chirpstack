#!/bin/bash
#!/bin/bash
set -e

echo "🔄 Actualizando paquetes del sistema..."
sudo apt update && sudo apt upgrade -y

echo "📦 Instalando dependencias necesarias..."
sudo apt install -y ca-certificates curl gnupg lsb-release

echo "🔐 Agregando la clave GPG oficial de Docker..."
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

echo "📝 Agregando el repositorio de Docker (Ubuntu)..."
sudo tee /etc/apt/sources.list.d/docker.sources > /dev/null <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Signed-By: /etc/apt/keyrings/docker.asc
EOF

echo "🔄 Actualizando el índice de paquetes..."
sudo apt update

echo "🐳 Instalando Docker Engine y Docker Compose plugin..."
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

echo "👤 Agregando el usuario actual al grupo 'docker'..."
sudo usermod -aG docker $USER

echo "✅ Instalación completada. Cierra sesión y vuelve a entrar para aplicar el grupo."
