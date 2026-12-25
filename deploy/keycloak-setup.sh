#!/bin/bash
# Creates the Keycloak client that user-service uses to delete accounts (GDPR erasure).
# Runs INSIDE the Keycloak container. Safe to run again, for example to change the secret.
#
# Docker Compose:
#   docker compose exec -T -e CLIENT_SECRET="..." keycloak bash -s < deploy/keycloak-setup.sh
# Kubernetes:
#   kubectl -n grocery-list exec -i deploy/keycloak -- env CLIENT_SECRET="..." bash -s < deploy/keycloak-setup.sh
#
# The same secret goes to user-service as KEYCLOAK_ADMIN_CLIENT_SECRET
# (.env locally, the grocery-secrets Secret on the cluster).
set -euo pipefail

: "${CLIENT_SECRET:?Set CLIENT_SECRET}"
REALM=grocery
CLIENT=grocery-user-service
CONFIG=$(mktemp)
trap 'rm -f "$CONFIG"' EXIT

kcadm() { /opt/keycloak/bin/kcadm.sh "$@" --config "$CONFIG"; }

# The container already has the admin login in its environment
kcadm config credentials --server "http://localhost:8080${KC_HTTP_RELATIVE_PATH:-}" --realm master \
  --user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$KC_BOOTSTRAP_ADMIN_PASSWORD"

ID=$(kcadm get clients -r "$REALM" -q "clientId=$CLIENT" --fields id --format csv --noquotes)
if [ -z "$ID" ]; then
  # No browser login of any kind, only "log in as the service itself"
  kcadm create clients -r "$REALM" -s "clientId=$CLIENT" -s "secret=$CLIENT_SECRET" \
    -s publicClient=false -s serviceAccountsEnabled=true \
    -s standardFlowEnabled=false -s directAccessGrantsEnabled=false
else
  kcadm update "clients/$ID" -r "$REALM" -s "secret=$CLIENT_SECRET"
fi

# manage-users is the smallest built-in role that may delete a user
kcadm add-roles -r "$REALM" --uusername "service-account-$CLIENT" \
  --cclientid realm-management --rolename manage-users

echo "Done: client '$CLIENT' can delete accounts in realm '$REALM'"
