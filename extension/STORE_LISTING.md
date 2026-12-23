# Chrome Web Store listing — JobPilot Quick-Finish

Copy these fields into the Chrome Web Store Developer Dashboard. Do not upload this file; `scripts/pack-extension.sh` leaves it out of the zip.

## Store listing

**Name:** JobPilot Quick-Finish

**Summary (132 characters max):**
Autofill JobPilot applications in Chrome. You still clear CAPTCHAs and click Submit yourself.

**Description:**

JobPilot Quick-Finish fills Greenhouse, Lever, and Ashby application forms from the JobPilot queue you already reviewed.

1. Sign in to JobPilot and open Quick-Finish.
2. Install this extension, then click Connect Extension. You do not need to copy a token.
3. Open a held application. The extension fills known fields and attaches the tailored resume.
4. You clear any CAPTCHA and click the employer Submit button yourself.
5. Mark the application submitted so JobPilot can open the next one.

The extension never bypasses CAPTCHAs and never clicks Submit. It does not sell data and it does not track general browsing history.

Privacy policy: https://jobpilot-six-indol.vercel.app/privacy

**Category:** Productivity

**Language:** English

**Homepage:** https://jobpilot-six-indol.vercel.app

**Privacy policy URL:** https://jobpilot-six-indol.vercel.app/privacy

## Single purpose

JobPilot Quick-Finish has one purpose: fill a JobPilot user's own job application forms in Chrome from their JobPilot queue, then stop so the person can complete CAPTCHA and Submit.

## Permission justifications

| Permission | Why it is required |
| --- | --- |
| `storage` | Saves the JobPilot app URL and the connection token in Chrome local storage after the user clicks Connect. |
| `activeTab` | Lets **Autofill Current Tab** act on the tab the user is looking at after they click the extension. |
| `scripting` | Injects `content.js` into that current tab when the application is hosted on a custom careers domain, after the user click. |
| `https://jobpilot-six-indol.vercel.app/*` | Calls the signed-in user's JobPilot queue, payload, and resume APIs, and runs the Quick-Finish connect bridge. |
| `https://jobs.ashbyhq.com/*` | Autofills Ashby application forms from the user's queue. |
| `https://boards.greenhouse.io/*` | Autofills classic Greenhouse boards. |
| `https://job-boards.greenhouse.io/*` | Autofills current Greenhouse job boards. |
| `https://job-boards.eu.greenhouse.io/*` | Autofills EU Greenhouse job boards. |
| `https://jobs.lever.co/*` | Autofills Lever application forms. |
| Optional `http://localhost:3000/*` | Local development only. Production users are not asked for this unless they point the extension at a local JobPilot app. |

The extension does **not** request `<all_urls>`, `https://*/*`, or `http://*/*`.

`externally_connectable` is limited to the JobPilot production origin and localhost so the signed-in Quick-Finish page can complete one-click connect.

## Packaging

```bash
bash scripts/pack-extension.sh
```

Upload `dist/jobpilot-extension.zip`. Confirm `manifest.json` is at the zip root, not inside an `extension/` folder.

## Publishing checklist

1. Deploy the web app so `/privacy` is public and `/quick-finish` can mint tokens for signed-in users.
2. Set `NEXT_PUBLIC_CHROME_WEB_STORE_URL` on Vercel after the listing has a public URL.
3. Run `bash scripts/pack-extension.sh` and inspect the zip.
4. Open the [Chrome Web Store Developer Dashboard](https://chrome.google.com/webstore/devconsole).
5. Create a new item and upload the zip.
6. Paste the summary, description, category, homepage, and privacy policy URL from this file.
7. Upload the 128×128 icon and at least one screenshot of Quick-Finish plus the filled form HUD.
8. Fill the privacy questionnaire: the extension handles personally identifiable information (name, email, phone, resume) only to autofill the user's own applications. It does not sell data.
9. Justify each permission with the table above.
10. Certify that the extension's single purpose is application autofill for JobPilot users.
11. Submit for review. After approval, put the store URL in `NEXT_PUBLIC_CHROME_WEB_STORE_URL` and redeploy the web app.
12. Install from the store, sign in, open `/quick-finish`, click **Connect Extension**, and confirm the popup shows Connected.

## After publish

- Keep CAPTCHA and Submit with the user. Do not add auto-submit or CAPTCHA solving.
- If the production hostname changes, update `host_permissions`, `externally_connectable`, the Quick-Finish bridge matches, and this listing together.
