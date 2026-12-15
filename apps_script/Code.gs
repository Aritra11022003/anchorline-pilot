/**
 * Anchorline pilot: sheet adapter. Bind this script to the spreadsheet "Anchorline pilot".
 * Script property APPS_SCRIPT_TOKEN holds the shared secret (Project Settings > Script properties).
 *
 *   GET                                  -> health JSON (no data, no secrets)
 *   POST {token, tab, row}               -> append one row (columns created from the row's keys)
 *   POST {token, tab, action: "read"}    -> {ok, rows: [{header: value, ...}]}
 *
 * Every cell is stored as plain text so Sheets never reinterprets dates or numbers.
 */
var TABS = ['Trades', 'Decisions', 'Sources', 'Reports', 'Costs'];

function doGet() {
  return out_({ ok: true, service: 'anchorline-sheet-adapter', tabs: TABS, time: new Date().toISOString() });
}

function doPost(e) {
  try {
    var body = JSON.parse(e.postData.contents);
    var token = PropertiesService.getScriptProperties().getProperty('APPS_SCRIPT_TOKEN');
    if (!token || body.token !== token) return out_({ ok: false, error: 'unauthorized' });
    if (TABS.indexOf(body.tab) < 0) return out_({ ok: false, error: 'unknown tab' });
    var sheet = tab_(body.tab);
    if (body.action === 'read') return out_({ ok: true, rows: read_(sheet) });
    if (body.row && typeof body.row === 'object') {
      var lock = LockService.getScriptLock();
      lock.waitLock(20000);
      try { append_(sheet, body.row); } finally { lock.releaseLock(); }
      return out_({ ok: true });
    }
    return out_({ ok: false, error: 'bad request' });
  } catch (err) {
    return out_({ ok: false, error: String(err) });
  }
}

function tab_(name) {
  var ss = SpreadsheetApp.getActiveSpreadsheet();
  return ss.getSheetByName(name) || ss.insertSheet(name);
}

function append_(sheet, row) {
  var width = Math.max(sheet.getLastColumn(), 1);
  var headers = sheet.getLastRow() === 0 ? [] : sheet.getRange(1, 1, 1, width).getValues()[0].map(String);
  Object.keys(row).forEach(function (k) { if (headers.indexOf(k) < 0) headers.push(k); });
  sheet.getRange(1, 1, 1, headers.length).setValues([headers]).setFontWeight('bold');
  var values = headers.map(function (h) {
    var v = row[h];
    return v === undefined || v === null ? '' : String(v);
  });
  var target = sheet.getRange(sheet.getLastRow() + 1, 1, 1, headers.length);
  target.setNumberFormat('@').setValues([values]);
}

function read_(sheet) {
  if (sheet.getLastRow() < 2) return [];
  var data = sheet.getDataRange().getValues();
  var headers = data[0].map(String);
  return data.slice(1).map(function (r) {
    var o = {};
    headers.forEach(function (h, i) { o[h] = r[i] instanceof Date ? r[i].toISOString() : String(r[i]); });
    return o;
  });
}

function out_(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}
