# VoltBay on Google Cloud (Mumbai, asia-south1). Run from this folder in PowerShell after:
#   gcloud auth login
# Safe to run again: steps that already exist are skipped.
# Not "Stop": in Windows PowerShell 5.1 gcloud's progress text on stderr would abort the script. Check exit codes instead.
$ErrorActionPreference = "Continue"
function Check($what) { if ($LASTEXITCODE -ne 0) { throw "$what failed (exit code $LASTEXITCODE)" } }
$PROJECT = "YOUR_PROJECT_ID"
$REGION  = "asia-south1"
$BUCKET  = "$PROJECT-voltbay"
$SA      = "voltbay-run@$PROJECT.iam.gserviceaccount.com"

function Step($t) { Write-Host "`n== $t" -ForegroundColor Green }
function Try-Run([scriptblock]$b) { try { & $b 2>&1 | Out-Host } catch { Write-Host "  (skipped: $($_.Exception.Message))" } }

Step "Project"
gcloud config set project $PROJECT

Step "Turn on the services (takes a minute the first time)"
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com `
  firestore.googleapis.com bigquery.googleapis.com storage.googleapis.com aiplatform.googleapis.com logging.googleapis.com
Check "Turning on services"

Step "Firestore database (bot setup versions)"
$db = gcloud firestore databases list --format="value(name)" 2>$null
if (-not $db) { gcloud firestore databases create --location=$REGION --type=firestore-native; Check "Creating Firestore" } else { Write-Host "  exists" }

Step "BigQuery logbook table"
Try-Run { bq --location=$REGION mk --dataset "${PROJECT}:voltbay" }
Try-Run { bq mk --table "${PROJECT}:voltbay.logbook" "event:STRING,ts:FLOAT,day:STRING,turn_id:STRING,payload:STRING" }

Step "Storage bucket (audit reports)"
Try-Run { gcloud storage buckets create "gs://$BUCKET" --location=$REGION --uniform-bucket-level-access }

Step "Service account for the app, with only the access it needs"
Try-Run { gcloud iam service-accounts create voltbay-run --display-name "VoltBay app" }
foreach ($role in "roles/datastore.user","roles/bigquery.jobUser","roles/bigquery.dataEditor","roles/aiplatform.user","roles/logging.logWriter") {
  gcloud projects add-iam-policy-binding $PROJECT --member "serviceAccount:$SA" --role $role --condition=None --quiet | Out-Null
  Check "Granting $role"
}
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" --member "serviceAccount:$SA" --role roles/storage.objectAdmin | Out-Null
Check "Granting bucket access"

Step "Admin key for the demo buttons (play a day, reset)"
$keyFile = Join-Path $PSScriptRoot "admin-key.txt"
if (-not (Test-Path $keyFile)) { -join ((48..57)+(97..122) | Get-Random -Count 24 | ForEach-Object {[char]$_}) | Set-Content $keyFile }
$ADMIN = (Get-Content $keyFile).Trim()

Step "Build and deploy the app to Cloud Run (3 to 6 minutes)"
gcloud run deploy voltbay --source . --region $REGION --service-account $SA `
  --allow-unauthenticated --max-instances 1 --memory 1Gi --cpu 1 --no-cpu-throttling --timeout 300 `
  --set-env-vars "VB_STORE=gcp,GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=$PROJECT,GOOGLE_CLOUD_LOCATION=global,VB_BUCKET=$BUCKET,VB_AUDIT_AT=off,VB_ADMIN_KEY=$ADMIN"
Check "Cloud Run deploy"

$URL = gcloud run services describe voltbay --region $REGION --format "value(status.url)"
Write-Host "`nVoltBay is live: $URL" -ForegroundColor Cyan
Write-Host "Admin key (for play-day and reset) is in admin-key.txt. Keep it private."
