// Paste into your Google Sheet: Extensions > Apps Script. Setup steps are in README.md.
const HEADERS = ["id", "received", "name", "phone", "city", "service", "urgency", "notes"];

function doPost(e) {
  const lock = LockService.getScriptLock();
  try {
    lock.waitLock(10000);
    const data = JSON.parse(e.postData.contents);
    const secret = PropertiesService.getScriptProperties().getProperty("SECRET");
    if (!secret || data.secret !== secret) return answer(false);
    const sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
    if (sheet.getLastRow() === 0) sheet.appendRow(HEADERS);
    const ids = sheet.getRange(1, 1, sheet.getLastRow(), 1).getValues().map(r => String(r[0]));
    const found = ids.indexOf(String(data.id));
    const rowNumber = found > 0 ? found + 1 : sheet.getLastRow() + 1;
    const received = found > 0 ? sheet.getRange(rowNumber, 2).getValue() : new Date().toISOString();
    const row = HEADERS.map(h => String((h === "received" ? received : data[h]) || ""));
    // Plain text format, so a visitor can't put a formula in your sheet.
    sheet.getRange(rowNumber, 1, 1, row.length).setNumberFormat("@").setValues([row]);
    return answer(true);
  } catch (err) {
    return answer(false);
  } finally {
    lock.releaseLock();
  }
}

function answer(ok) {
  return ContentService.createTextOutput(JSON.stringify({ ok })).setMimeType(ContentService.MimeType.JSON);
}
