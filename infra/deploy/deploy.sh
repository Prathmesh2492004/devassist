#!/bin/bash
# Runs on the app server: ./deploy.sh <image tag>. Called by .github/workflows/deploy.yml
# through SSM Run Command. Writes .env, pulls the images and restarts what changed.
set -euo pipefail
cd /opt/devassist
tag="$1"
# settings.env is written by the startup script.
set -a
# shellcheck source=/dev/null
. ./settings.env
set +a

# The app's settings: every SSM parameter under the prefix becomes a variable, e.g.
# /devassist-prod/app/GITHUB_CLIENT_SECRET -> GITHUB_CLIENT_SECRET. Secrets are SecureStrings.
aws ssm get-parameters-by-path --region "$AWS_REGION" --path "$PARAMETER_PREFIX/app/" \
  --with-decryption --recursive --query 'Parameters[].[Name,Value]' --output text \
  | while IFS=$'\t' read -r name value; do printf '%s=%s\n' "${name##*/}" "$value"; done \
  > .env.new

# RDS keeps the database password in Secrets Manager (and rotates it), so read it each deploy.
password=$(aws secretsmanager get-secret-value --region "$AWS_REGION" --secret-id "$DB_SECRET_ARN" \
  --query SecretString --output text | jq -r .password | jq -sRr @uri)
{
  echo "DATABASE_URL=postgresql+psycopg://devassist:$password@$DB_HOST:5432/devassist?sslmode=require"
  echo "ENVIRONMENT=production"
  echo "PUBLIC_API_URL=$PUBLIC_API_URL"
  echo "WEB_URL=$WEB_URL"
  echo "CORS_ORIGINS=[\"$WEB_URL\"]"
  echo "GITHUB_WEBHOOK_URL=$PUBLIC_API_URL/webhooks/github"
} >> .env.new
chmod 600 .env.new
mv .env.new .env

cat > .deploy.env <<VARS
REGISTRY=$REGISTRY
TAG=$tag
AWS_REGION=$AWS_REGION
LOG_GROUP=$LOG_GROUP
VARS

aws ecr get-login-password --region "$AWS_REGION" | docker login --username AWS --password-stdin "$REGISTRY"
docker compose --env-file .deploy.env pull --quiet
docker compose --env-file .deploy.env up -d --remove-orphans
docker image prune -af --filter "until=168h"

aws ssm put-parameter --region "$AWS_REGION" --name "$PARAMETER_PREFIX/image-tag" \
  --value "$tag" --type String --overwrite > /dev/null
echo "Deployed $tag"
