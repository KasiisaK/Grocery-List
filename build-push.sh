#!/bin/sh
# Build and push all images for the cluster:  sh build-push.sh v2
set -e
TAG=${1:-v2}
OWNER=kasiisak
DOMAIN=group-13-m7011e-ltu.se

for SVC in user-service list-service item-service notification-service recipe-service; do
  docker build -t ghcr.io/$OWNER/grocery-$SVC:$TAG --build-arg SERVICE=$SVC ./services
  docker push ghcr.io/$OWNER/grocery-$SVC:$TAG
done

docker build -t ghcr.io/$OWNER/grocery-frontend:$TAG \
  --build-arg VITE_API_URL=https://$DOMAIN \
  --build-arg VITE_KEYCLOAK_URL=https://$DOMAIN/auth ./frontend
docker push ghcr.io/$OWNER/grocery-frontend:$TAG
