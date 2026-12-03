/**
 * India Trader - Google Sheet storage.
 * Paste this into the Google Sheet: Extensions -> Apps Script, replacing any code there.
 * 1. Change TOKEN below to your own secret phrase (use the same phrase in Streamlit secrets).
 * 2. Save, then Deploy -> New deployment -> type "Web app",
 *    Execute as: Me, Who has access: Anyone -> Deploy -> copy the Web app URL.
 */
const TOKEN = 'CHANGE-ME-to-a-long-secret-phrase';

function sheet_(name) {
  const ss = SpreadsheetApp.getActiveSpreadsheet();
  let sh = ss.getSheetByName(name);
  if (!sh && name === 'Trades' && ss.getSheets().length === 1 && !ss.getSheetByName('Picks')) {
    sh = ss.getSheets()[0].setName('Trades');   // reuse the sheet's first tab
  }
  return sh || ss.insertSheet(name);
}

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj))
    .setMimeType(ContentService.MimeType.JSON);
}

// Read a tab: GET <url>?token=...&sheet=Trades
function doGet(e) {
  if (!e || !e.parameter || e.parameter.token !== TOKEN) return out_({ error: 'bad token' });
  const sh = sheet_(e.parameter.sheet || 'Trades');
  const values = sh.getLastRow() ? sh.getDataRange().getDisplayValues() : [];
  return out_({ values: values });
}

// Replace a tab's contents: POST {"token":..., "sheet":"Trades", "values":[[header...],[row...]]}
function doPost(e) {
  const body = JSON.parse(e.postData.contents);
  if (body.token !== TOKEN) return out_({ error: 'bad token' });
  const lock = LockService.getScriptLock();
  lock.waitLock(20000);
  try {
    const sh = sheet_(body.sheet);
    const rows = body.values || [];
    sh.clearContents();
    if (rows.length) {
      const rng = sh.getRange(1, 1, rows.length, rows[0].length);
      rng.setNumberFormat('@');   // store as plain text so dates/numbers are not reformatted
      rng.setValues(rows);
      sh.setFrozenRows(1);
      sh.getRange(1, 1, 1, rows[0].length).setFontWeight('bold');
    }
    return out_({ ok: true, rows: rows.length });
  } finally {
    lock.releaseLock();
  }
}
