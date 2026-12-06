#!/usr/bin/env bash
# Short commands for Cloud Shell:  bash pahunch/s.sh <setup|deploy|url|latency|noise|gen|photos>
cd ~/pahunch/backend
PY=~/venv/bin/python
url() { gcloud run services describe pahunch --region us-central1 --format='value(status.url)' 2>/dev/null; }
case "$1" in
  setup)   ~/venv/bin/pip install -q google-cloud-texttospeech pillow websockets httpx 2>&1 | tail -2
           gcloud services enable texttospeech.googleapis.com --quiet && echo setup-ok ;;
  deploy)  bash deploy/cloudrun.sh > ~/deploy.txt 2>&1; tail -6 ~/deploy.txt ;;
  url)     url ;;
  latency) $PY scripts/bench_voice.py --url "$(url)" --snr clean --cases short --repeat 3 --out ~/bench_latency.json > ~/bench_latency.log 2>&1; tail -14 ~/bench_latency.log ;;
  noise)   $PY scripts/bench_voice.py --url "$(url)" --snr clean,15,5,0 --out ~/bench_noise.json > ~/bench_noise.log 2>&1; tail -34 ~/bench_noise.log ;;
  gen)     PAHUNCH_GCP_PROJECT=pahunch-ai $PY scripts/eval_damage.py --generate 12 > ~/gen.log 2>&1; tail -4 ~/gen.log ;;
  photos)  $PY scripts/eval_damage.py --out ~/eval_damage.json > ~/eval_damage.log 2>&1; tail -70 ~/eval_damage.log ;;
  final)   gcloud config set project pahunch-ai >/dev/null 2>&1; bash deploy/cloudrun.sh > ~/deploy.txt 2>&1; tail -3 ~/deploy.txt
           $PY scripts/qa_e2e.py --url "$(url)" --only T5,T15 --out ~/qa_t5.json > ~/qa5.log 2>&1; tail -25 ~/qa5.log; echo "APP: $(url)/app/" ;;
  phase9)  gcloud config set project pahunch-ai >/dev/null 2>&1; A=~/pahunch/backend/app/static/demo_audio
           $PY scripts/demo_check.py --url x --audio-dir $A --lines-only && echo lines-ok
           bash deploy/cloudrun.sh > ~/deploy.txt 2>&1; tail -4 ~/deploy.txt
           $PY scripts/demo_check.py --url "$(url)" --audio-dir $A --out ~/demo_check.json > ~/demo.log 2>&1; tail -20 ~/demo.log
           bash deploy/cloudrun.sh > ~/deploy2.txt 2>&1; tail -2 ~/deploy2.txt; echo PHASE9-DONE ;;
  phase10) gcloud config set project pahunch-ai >/dev/null 2>&1; bash deploy/cloudrun.sh > ~/deploy.txt 2>&1; tail -3 ~/deploy.txt
           $PY scripts/order_check.py --url "$(url)" > ~/order.log 2>&1; tail -9 ~/order.log
           curl -s -XPOST "$(url)/api/v1/demo/reset?scenario=final_demo"; echo; echo PHASE10-DONE ;;
  apk)     cd ~/pahunch/android-app && npm install --no-audit --no-fund 2>&1 | tail -1 && npx --yes eas-cli@latest whoami ;;
  *)       echo "usage: bash pahunch/s.sh setup|deploy|url|latency|noise|gen|photos" ;;
esac
