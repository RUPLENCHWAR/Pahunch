#!/usr/bin/env bash
# Deploy Pahunch to Cloud Run + Cloud SQL in us-central1 (same region as Gemini Live on Vertex AI → lowest latency).
# Idempotent: safe to re-run. Costs stay inside the free credits (smallest Cloud SQL tier, 1 small Cloud Run instance);
# the budget guard (pahunch-credits-guard → billing cut-off) stays active. Run from ~/pahunch/backend in Cloud Shell:
#   bash deploy/cloudrun.sh 2>&1 | tee ~/deploy.txt
set -euo pipefail
PROJECT=pahunch-ai
REGION=us-central1
SQL=pahunch-db
SVC=pahunch
SA=pahunch-run
DB=pahunch
DBUSER=pahunch

gcloud config set project "$PROJECT" >/dev/null
echo "== enabling APIs"
gcloud services enable run.googleapis.com sqladmin.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  secretmanager.googleapis.com aiplatform.googleapis.com texttospeech.googleapis.com storage.googleapis.com --quiet

echo "== Cloud SQL ($SQL, smallest tier)"
if ! gcloud sql instances describe "$SQL" >/dev/null 2>&1; then
  gcloud sql instances create "$SQL" --database-version=POSTGRES_16 --edition=ENTERPRISE --tier=db-f1-micro \
    --region="$REGION" --storage-size=10 --storage-type=HDD --no-backup --quiet
fi
gcloud sql databases describe "$DB" --instance="$SQL" >/dev/null 2>&1 || gcloud sql databases create "$DB" --instance="$SQL" --quiet

echo "== database password in Secret Manager (never printed)"
if ! gcloud secrets describe pahunch-db-url >/dev/null 2>&1; then
  PW=$(openssl rand -hex 16)
  gcloud sql users create "$DBUSER" --instance="$SQL" --password="$PW" --quiet 2>/dev/null \
    || gcloud sql users set-password "$DBUSER" --instance="$SQL" --password="$PW" --quiet
  printf 'postgresql+psycopg://%s:%s@/%s?host=/cloudsql/%s:%s:%s' "$DBUSER" "$PW" "$DB" "$PROJECT" "$REGION" "$SQL" \
    | gcloud secrets create pahunch-db-url --data-file=- --replication-policy=automatic --quiet
fi

echo "== service account $SA (least privilege)"
SA_EMAIL="$SA@$PROJECT.iam.gserviceaccount.com"
gcloud iam service-accounts describe "$SA_EMAIL" >/dev/null 2>&1 || gcloud iam service-accounts create "$SA" --display-name="Pahunch Cloud Run" --quiet
for role in roles/aiplatform.user roles/cloudsql.client roles/secretmanager.secretAccessor; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA_EMAIL" --role="$role" --condition=None --quiet >/dev/null
done

echo "== claim-photo bucket (private, uniform access, bucket-level grant only)"
BUCKET="$PROJECT-pahunch-photos"
gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1 || \
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" --uniform-bucket-level-access --public-access-prevention --quiet
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member="serviceAccount:$SA_EMAIL" \
  --role=roles/storage.objectAdmin --quiet >/dev/null

echo "== deploying (build from source)"
gcloud run deploy "$SVC" --source . --region "$REGION" --service-account "$SA_EMAIL" \
  --add-cloudsql-instances "$PROJECT:$REGION:$SQL" \
  --set-secrets "PAHUNCH_DATABASE_URL=pahunch-db-url:latest" \
  --set-env-vars "PAHUNCH_ENV=cloud,PAHUNCH_ALLOW_RESET=1,PAHUNCH_GEMINI_BACKEND=vertex,PAHUNCH_GCP_PROJECT=$PROJECT,PAHUNCH_GCP_LOCATION=$REGION,PAHUNCH_LIVE_THINKING_LEVEL=,PAHUNCH_PHOTO_BUCKET=$BUCKET" \
  --allow-unauthenticated --timeout=3600 --session-affinity --cpu=1 --memory=1Gi \
  --min-instances=1 --max-instances=2 --concurrency=40 --quiet

URL=$(gcloud run services describe "$SVC" --region "$REGION" --format='value(status.url)')
echo "== deployed: $URL"
curl -s "$URL/health"; echo
echo "Voice Lab:  $URL/voice-lab"
echo "Dashboard:  $URL/dispatcher/"
echo "Driver app: $URL/app/"
