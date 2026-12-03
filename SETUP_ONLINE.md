# Run India Trader online (works on laptop + phone, nothing to install)

Takes about 15 minutes, once. You need a Google account (you have one) and a free GitHub account.

## Part A - Connect the Google Sheet (5 min)

1. Open the Google Sheet **"India Trader - Trade Log"** in your Google Drive.
2. Menu **Extensions → Apps Script**. A code editor opens.
3. Delete everything in the editor. Open `google_sheet_backend.gs` from this folder (Notepad is fine), copy all of it and paste it in.
4. On the line `const TOKEN = 'CHANGE-ME-to-a-long-secret-phrase';`, replace the text between the quotes with your own secret phrase, e.g. `tiger-mango-4471-river`. Write it down; you'll need it in Part C.
5. Click the 💾 **Save** icon.
6. Click **Deploy → New deployment**. Click the ⚙️ gear next to "Select type" and choose **Web app**.
   * Execute as: **Me**
   * Who has access: **Anyone**
7. Click **Deploy → Authorize access**. Choose your Google account.
   * If you see *"Google hasn't verified this app"*, click **Advanced → Go to … (unsafe)**. This is your own script, so it's safe. Then click **Allow**.
8. Copy the **Web app URL**. It ends in `/exec`. Keep it for Part C.

## Part B - Put the code on GitHub (5 min)

1. Sign up at **github.com** (free).
2. Click **+** (top right) → **New repository**.
   * Name: `india-trader`
   * Choose **Private**
   * Click **Create repository**
3. On the next page, click the link **"uploading an existing file"**.
4. Unzip a **fresh copy** of India_Trader_App.zip. Open the `india_trader` folder and select **everything inside it**: `app.py`, `trader` folder, `requirements.txt`, etc. Drag it all onto the GitHub page.
   * Don't upload a `.venv` folder if your old copy has one. It is huge and not needed.
5. Click **Commit changes**.

## Part C - Launch on Streamlit Community Cloud (5 min)

1. Go to **share.streamlit.io** and click **Continue with GitHub**. Allow access.
2. Click **Create app** and choose the option to deploy from a GitHub repository. If Streamlit asks to access private repositories, allow it.
   * Repository: `your-name/india-trader`
   * Branch: `main`
   * Main file path: `app.py`
3. Click **Advanced settings**.
   * Python version: **3.12**
   * In **Secrets**, paste the two lines below, using your URL from Part A step 8 and your phrase from step 4:
     ```
     GSHEET_URL = "https://script.google.com/macros/s/PASTE-YOURS/exec"
     GSHEET_TOKEN = "tiger-mango-4471-river"
     ```
   * Click **Save**.
4. Click **Deploy**. The first build takes 2-4 minutes. You'll get a link like `https://india-trader-xxxx.streamlit.app`.
5. Make it private: in the app, open **⋮ → Settings → Sharing**. Set who can view to **only specific people** and add your own email.
6. Open the link on your phone and choose **Add to Home Screen**. It now works like an app.

The caption under the header should say **"Trades & picks saved to: Google Sheet"**. Click **Add all picks to my trade tracker**. Rows will appear in your Google Sheet (tab *Trades*), and each day's picks go to a tab called *Picks*.

## Good to know

* If the app hasn't been opened for a few days, Streamlit puts it to sleep. Click **"Yes, get this app back up"**. It wakes in about 30 seconds.
* NSE usually blocks cloud servers, so corporate actions come from Yahoo's calendar in the online version.
* To change the code later: upload the changed file to GitHub. The app updates itself in a minute.
* Error **"bad token"**: the phrase in Streamlit secrets doesn't match `TOKEN` in the Apps Script.
* Error **"Could not read the Google Sheet"**: check the URL ends in `/exec` and that access is set to **Anyone**.
* If you edit the Apps Script later, use **Deploy → Manage deployments → ✏️ → Version: New version → Deploy**, so the URL stays the same.
