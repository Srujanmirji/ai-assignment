import { useState } from "react";
import { ArrowUpRight, Trash2 } from "lucide-react";

export function Learn() {
  return <section className="subpage">
    <header className="page-header"><h1>How trust is measured</h1><p>Use the score to decide which findings to inspect before sharing information with a website.</p></header>
    <div className="panel article">
      <h2>What the scan checks</h2>
      <p>Trust Analyzer checks the connection and certificate, response headers, policies and contact pages, site identity, known trackers, reputation sources, and redirects.</p>
      <h2>How points add up</h2>
      <p>Each check earns points based on the evidence. The score uses the points available to checks that ran. Serious risk signals can cap the result, and confidence reflects how much evidence the scanner could gather.</p>
      <h2>How to read a result</h2>
      <ul><li><strong>Passed</strong> means the scanner verified the expected signal.</li><li><strong>Partial</strong> means the available evidence met part of the check.</li><li><strong>Failed</strong> means the evidence did not satisfy the check.</li><li><strong>Unavailable</strong> means the scanner could not verify a result.</li></ul>
      <h2>Limits of the scan</h2><p>The report reflects what the scanner could see at the time. A high score cannot establish who operates the site or what happens after sign-in or checkout.</p>
    </div>
  </section>;
}

export function ApiDocumentation() {
  return <section className="subpage">
    <header className="page-header"><h1>API documentation</h1><p>Run scans and inspect the same structured reports the dashboard uses.</p></header>
    <div className="panel article">
      <h2>Analyze a website</h2><p>Send a public HTTP or HTTPS URL to <code>POST /api/scan</code>. The response contains scores, findings, and the evidence behind them.</p>
      <pre>{'POST /api/scan\nContent-Type: application/json\n\n{ "url": "https://example.com" }'}</pre>
      <h2>Ask about a scan</h2><p>Pass the same <code>session_id</code> to <code>POST /api/scan</code> and <code>POST /api/chat</code> to ask about that report.</p>
      <h2>Check the links in a message</h2><p><code>POST /api/links</code> takes the text of a message and scans up to five sites it links to. Each result includes its own <code>session</code> for follow-up questions.</p>
      <pre>{'POST /api/links\n\n{ "text": "Your parcel is held: https://example.com/pay" }'}</pre>
      <h2>Compare two websites</h2><p><code>POST /api/compare</code> scans both and returns the two reports with a category-by-category comparison.</p>
      <pre>{'POST /api/compare\n\n{ "a": "example.com", "b": "example.org" }'}</pre>
      <h2>Share a report</h2><p><code>POST /api/share</code> with the <code>session_id</code> and <code>scanned_at</code> of a scan returns a short path such as <code>/r/abc123</code>. <code>GET /api/share/&#123;id&#125;</code> returns that report for 30 days.</p>
      <div className="info-actions"><a className="button primary" href="/docs" target="_blank" rel="noreferrer">Open interactive docs <ArrowUpRight size={17}/></a><a className="button outline" href="/openapi.json" target="_blank" rel="noreferrer">OpenAPI schema <ArrowUpRight size={17}/></a></div>
    </div>
  </section>;
}

export function Settings({ animated, setAnimated, scanCount, clear }: {
  animated: boolean; setAnimated: (value: boolean) => boolean; scanCount: number; clear: () => boolean;
}) {
  const [confirm, setConfirm] = useState(false);
  const [message, setMessage] = useState("");
  return <section className="subpage">
    <header className="page-header"><h1>Settings</h1><p>Manage display preferences and scans saved in this browser.</p></header>
    <section className="panel settings-group" aria-labelledby="display-heading">
      <h2 id="display-heading">Display</h2>
      <label className="setting-row">
        <span><strong>Dashboard motion</strong><span>Animate the globe and score. Your device’s reduced-motion setting takes priority.</span></span>
        <input type="checkbox" role="switch" className="switch" checked={animated} onChange={(event) => setMessage(setAnimated(event.target.checked) ? "" : "Motion preference could not be saved in this browser.")}/>
      </label>
    </section>
    <section className="panel settings-group" aria-labelledby="storage-heading">
      <h2 id="storage-heading">Scan storage</h2>
      <div className="setting-row">
        <span><strong>Saved scans</strong><span>{scanCount} {scanCount === 1 ? "scan" : "scans"} in this browser. History keeps up to 50 scans for 30 days.</span></span>
        {!confirm && <button type="button" className="button outline" disabled={!scanCount} onClick={() => { setConfirm(true); setMessage(""); }}><Trash2 size={17}/>Clear history</button>}
      </div>
      {confirm && <div className="clear-confirm"><p>Remove all saved scans and reports from this browser?</p>
        <button className="button outline" type="button" onClick={() => setConfirm(false)}>Cancel</button>
        <button className="button danger" type="button" onClick={() => { setMessage(clear() ? "Scan history cleared." : "Browser storage could not be cleared."); setConfirm(false); }}>Clear saved scans</button>
      </div>}
    </section>
    {message && <p className="notice" role="status">{message}</p>}
  </section>;
}
