import { ArrowRight, Fingerprint, Link2, Radar, Route, ShieldCheck } from "lucide-react";

const capabilities = [
  [ShieldCheck, "Security"], [Radar, "Reputation"], [Fingerprint, "Privacy"],
  [Link2, "Trackers"], [Route, "Redirects"],
] as const;

export function Capabilities() {
  return <ul className="capabilities" aria-label="Scan capabilities">{capabilities.map(([Icon, name]) => <li key={name}><Icon size={17}/>{name}</li>)}</ul>;
}

export function ScanForm({ value, setValue, onSubmit, onCancel, loading, disabled, error }: {
  value: string; setValue: (value: string) => void; onSubmit: () => void; onCancel: () => void; loading: boolean; disabled: boolean; error: string;
}) {
  return <div className="scan-control">
    <form className="scan-form" onSubmit={(event) => { event.preventDefault(); onSubmit(); }}>
      <label className="scan-field" htmlFor="scan-url"><Link2 size={21} aria-hidden="true"/><span className="sr-only">Website URL</span>
        <input id="scan-url" type="text" inputMode="url" enterKeyHint="go" autoComplete="url" autoCapitalize="none" spellCheck={false}
          maxLength={2048} readOnly={loading} value={value} placeholder="Enter a website URL" aria-invalid={Boolean(error)}
          aria-describedby={error ? "scan-error" : undefined} onChange={(event) => setValue(event.target.value)}/>
      </label>
      <button className="button primary" type="submit" disabled={loading || disabled}>{loading ? "Analyzing…" : "Analyze"}<ArrowRight size={17} aria-hidden="true"/></button>
    </form>
    {error && <p className="inline-error" id="scan-error" role="alert">{error}</p>}
    {loading && <div className="scan-pending" role="status"><span className="radar" aria-hidden="true"/><div><strong>Analysis in progress</strong><p>Checking the connection, pages and reputation. This usually takes under 10 seconds.</p></div>
      <button className="button outline" type="button" onClick={onCancel}>Cancel</button></div>}
  </div>;
}
