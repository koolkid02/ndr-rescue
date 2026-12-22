# Deploying on Render (free plan)

What you get: one web service built from the `Dockerfile`, a public `https://<name>.onrender.com` URL, the two
`/api/eval` hooks, `/health`, and the desk console at `/console`.

What you do not get on the free plan: a persistent disk. The SQLite file is on the container's own filesystem
and is lost on restart, redeploy and when the service sleeps after about 15 minutes idle. Conversations in
memory are lost at the same time. The first request after a sleep takes about a minute while the service starts.
Keep the hooks' TMS key in the request (it is never stored).

## Steps

1. Push `main` to GitHub (the repository must be reachable by Render; a public repo needs no extra access).
2. In Render: **New +** -> **Blueprint** -> connect the GitHub repository -> pick the `main` branch.
   Render reads `render.yaml` and shows one service, `ndr-rescue`, plan **Free**, region **Singapore**.
3. When it asks for **GEMINI_API_KEY**, paste the key (it is marked `sync: false`, so it is a dashboard secret and
   is never in git). Leave the others as they are. Click **Apply**.
   - To run without the model, set `LLM_PROVIDER` to `none` afterwards in **Environment**; the rules still work.
   - Use a paid Gemini key for real customers: Google may use free-tier content to improve its products.
4. Wait for the first deploy (the image build takes a few minutes). The service is live when the log shows
   `Application startup complete` and **Events** says "Deploy live".
5. Read the generated secrets: service -> **Environment** -> `CONSOLE_TOKEN` (reveal). `PHONE_HASH_KEY` is also
   generated there; do not change it later or old opt-out hashes stop matching.
6. Check it:
   - `curl https://<your-service>.onrender.com/health` -> `{"status":"ok"}`
   - Open `https://<your-service>.onrender.com/console`, enter the `CONSOLE_TOKEN` and any name, click Connect.
   - Start a chat with a sandbox AWB and your TMS key:
     ```
     curl -s https://<your-service>.onrender.com/api/eval/conversations -H 'Content-Type: application/json' \
       -d '{"awb":"<AWB>","tms_api_key":"<YOUR_TMS_KEY>"}'
     ```
     then send messages to `/api/eval/conversations/<id>/messages` with `{"text":"tomorrow 5 pm"}`.
7. Give the test harness the base URL. The hooks are on (`EVAL_HOOKS_ENABLED=true`). Turn them off after the
   evaluation by setting it to `false`.

## Notes

- To keep data across restarts: change `plan: free` to `plan: starter` and add
  `disk: {name: ndr-data, mountPath: /data, sizeGB: 1}` to the service in `render.yaml` (a disk needs a paid plan).
- To stop the sleep (cold starts), use a paid plan or ping `/health` every 10 minutes from an uptime monitor.
- Logs (service -> **Logs**) carry order ids and masked text only.
