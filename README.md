# WhatsApp + Meta Lead Ads + Conversions API (CRM) + link preview

Copy every file over your repo at the SAME path, then:

    cd backend
    pip install -r requirements.txt     # adds `cryptography`
    python manage.py migrate            # leads.0002, integrations.0001, integrations.0002
    (Render: build.sh runs migrate. Push to GitHub.)

Flutter: full restart (R).

## What you get
- WhatsApp message -> Lead + chat (reply inside Meta's 24 h window).
- Meta Lead Ads form -> Lead (no duplicates).
- Conversions API for CRM: when a Lead Ads lead changes status (Contacted, Follow-up,
  Proposal sent, Won, Lost, Converted) the stage is sent to Meta, so Meta can optimise ads
  for good leads. The first stage "Lead" is sent when the form arrives.
- Leads -> "WhatsApp & Meta" (Super Admin): save keys, Test connection, copy Callback URLs.
- Link preview meta tags for the web link.

## Conversions API for CRM - setup
1. Events Manager -> your Dataset (Pixel) -> copy the Dataset ID.
2. Create a System User token with the ads_management permission (Business Settings -> System users).
3. App: Leads -> WhatsApp & Meta -> Conversions API -> Edit -> Dataset ID + Access Token,
   "Send lead stages to Meta" = Yes. Press Test connection.
4. To test: Events Manager -> Test events -> copy the test code, paste in "Test event code".
   Events show in the Test events tab and are not used for training. Clear the code for production.
5. In Meta's ad setup choose the optimisation goal "Conversion Leads" and map the stage names.

Rules from Meta: only native Lead Ads (instant forms) are supported; every event needs the
lead's 15-17 digit lead id (we store it from the webhook), so only leads that arrived through
the Lead Ads webhook are reported. Events older than 7 days are ignored by Meta (we skip them).
Email and phone are SHA-256 hashed before sending.

## Security
- NEVER paste an access token in chat / screenshots / git. If you did, revoke it in Meta
  (Business Settings -> System users -> Revoke / Generate new token) and make a new one.
- Tokens are saved encrypted and never sent back to the app (only the last 4 characters).
  Or use Render env vars: WHATSAPP_PHONE_NUMBER_ID, WHATSAPP_ACCESS_TOKEN, WHATSAPP_VERIFY_TOKEN,
  META_APP_SECRET, META_PAGE_ACCESS_TOKEN, META_DATASET_ID, CAPI_ACCESS_TOKEN.
- Webhooks are accepted only with a valid Meta signature. No App Secret = nothing is accepted.
- Graph API version defaults to v27.0; override with env META_GRAPH_VERSION.

## Notes
- Free text WhatsApp replies only within 24 h of the customer's last message (template
  messages are not built yet).
- A bare 10-digit number is sent as +91 (env WHATSAPP_DEFAULT_COUNTRY_CODE to change).
- Render free plan sleeps; keep it awake (ping /api/health/) for real use.
- WhatsApp caches link previews; re-share after deploying, or use Facebook's Sharing Debugger.
