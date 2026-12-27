import { useCallback, useEffect, useMemo, useState } from "react";
import {
  Activity, AlertTriangle, Bell, CheckCircle2, ChevronRight,
  CloudRain, LayoutDashboard, MessageSquare,
  RefreshCw, Send, Thermometer, Waves, Wind
} from "lucide-react";
import {
  Area, AreaChart, CartesianGrid, ResponsiveContainer,
  Tooltip, XAxis, YAxis
} from "recharts";

const API = import.meta.env.VITE_API_URL || "http://127.0.0.1:5000";

type Page = "Overview" | "Monitoring" | "Alerts" | "SMS Center";

type Sensor = {
  temperature?: number;
  humidity?: number;
  soil_moisture?: number;
  rain_level?: number;
  air_quality?: number;
  distance?: number;
  risk?: string;
  timestamp?: string;
};

type Alert = {
  _id?: string;
  id?: string;
  type: string;
  severity: string;
  location: string;
  message: string;
  status: string;
  timestamp: string;
};

async function api(path: string, options?: RequestInit) {
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: {
      "Content-Type": "application/json",
      ...options?.headers
    }
  });

  const data = await response.json();

  if (!response.ok) {
    throw new Error(data.error || "Request failed");
  }

  return data;
}

const format = (value?: number, unit = "") =>
  value == null ? "—" : `${Number(value).toFixed(1)}${unit}`;

/* ───────── Visual helpers ───────── */

/** Closed, wobbly contour rings — reads as a topographic map. */
function contourPaths(cx: number, cy: number, count: number, step: number, seed: number) {
  const out: string[] = [];
  for (let k = 1; k <= count; k++) {
    const r = k * step;
    let d = "";
    for (let i = 0; i <= 90; i++) {
      const t = (i / 90) * Math.PI * 2;
      const wob =
        1 +
        0.16 * Math.sin(3 * t + seed + k * 0.28) +
        0.09 * Math.sin(5 * t + seed * 2.1 - k * 0.2) +
        0.05 * Math.sin(9 * t + seed * 0.7 + k * 0.5);
      const x = cx + Math.cos(t) * r * wob * 1.35;
      const y = cy + Math.sin(t) * r * wob * 0.8;
      d += `${i === 0 ? "M" : "L"}${x.toFixed(1)} ${y.toFixed(1)} `;
    }
    out.push(d + "Z");
  }
  return out;
}

function Contours({ className, variant }: { className?: string; variant: "page" | "map" }) {
  const rings = useMemo(
    () =>
      variant === "page"
        ? [...contourPaths(260, 220, 16, 46, 1.3), ...contourPaths(1180, 640, 14, 52, 4.1)]
        : [...contourPaths(430, 230, 15, 34, 2.2), ...contourPaths(130, 420, 7, 30, 5.6)],
    [variant]
  );
  const box = variant === "page" ? "0 0 1440 860" : "0 0 860 460";
  return (
    <svg className={className} viewBox={box} preserveAspectRatio="xMidYMid slice" aria-hidden="true">
      {rings.map((d, i) => (
        <path
          key={i}
          d={d}
          pathLength={1}
          style={{ ["--i" as string]: i }}
          className={i % 5 === 0 ? "index-line" : undefined}
        />
      ))}
    </svg>
  );
}

/** Pseudo-position on the map from a string, so a place always lands in the same spot. */
function pinSpot(key: string) {
  let h = 2166136261;
  for (let i = 0; i < key.length; i++) {
    h ^= key.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  const a = ((h >>> 0) % 1000) / 1000;
  const b = (((h >>> 10) >>> 0) % 1000) / 1000;
  // keep clear of the central station and the frame edges
  let x = 8 + a * 84;
  let y = 14 + b * 66;
  if (Math.abs(x - 50) < 12 && Math.abs(y - 48) < 14) x = x < 50 ? 30 : 70;
  return { x, y };
}

/** Chart-paper seismograph; amplitude follows model risk. */
function Seismograph({ amplitude }: { amplitude: number }) {
  const d = useMemo(() => {
    const W = 600, H = 70, mid = H / 2;
    let seed = 11;
    const rnd = () => {
      seed = (seed * 16807) % 2147483647;
      return seed / 2147483647 - 0.5;
    };
    let path = `M0 ${mid}`;
    for (let x = 4; x <= W; x += 4) {
      const burst = Math.max(0, Math.sin((x / W) * Math.PI * 3.2)) ** 3;
      const y = mid + (x === W ? 0 : rnd() * (3 + burst * 56 * amplitude));
      path += ` L${x} ${y.toFixed(1)}`;
    }
    return path;
  }, [amplitude]);

  return (
    <div className="trace" aria-hidden="true">
      <div className="trace-track" style={{ ["--trace-speed" as string]: `${20 - amplitude * 10}s` }}>
        {[0, 1].map(i => (
          <svg key={i} viewBox="0 0 600 70" preserveAspectRatio="none">
            <path d={d} vectorEffect="non-scaling-stroke" />
          </svg>
        ))}
      </div>
    </div>
  );
}

function App() {
  const [page, setPage] = useState<Page>("Overview");
  const [sensor, setSensor] = useState<Sensor | null>(null);
  const [weekly, setWeekly] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [smsLog, setSmsLog] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);

  const [sample, setSample] = useState({
    temperature: 29,
    humidity: 65,
    soil_moisture: 48,
    rain_level: 25,
    air_quality: 80,
    distance: 160
  });

  const [alertForm, setAlertForm] = useState({
    type: "General",
    severity: "Moderate",
    location: "",
    message: "",
    sms: false
  });

  const [smsMessage, setSmsMessage] = useState("");

  const refresh = useCallback(async () => {
    setLoading(true);
    setError("");

    const results = await Promise.allSettled([
      api("/latest-data"),
      api("/weekly-risk"),
      api("/alerts"),
      api("/sms-log")
    ]);

    if (results[0].status === "fulfilled") {
      setSensor(
        Object.keys(results[0].value || {}).length
          ? results[0].value
          : null
      );
    } else {
      setError("Unable to connect to Flask backend.");
    }

    if (results[1].status === "fulfilled") {
      setWeekly(results[1].value);
    }

    if (results[2].status === "fulfilled") {
      setAlerts(results[2].value);
    }

    if (results[3].status === "fulfilled") {
      setSmsLog(results[3].value);
    }

    setLoading(false);
  }, []);

  useEffect(() => {
    refresh();

    const timer = window.setInterval(refresh, 15000);

    return () => window.clearInterval(timer);
  }, [refresh]);

  const risk = sensor?.risk || "NO DATA";

  const activeAlerts = alerts.filter(
    a => a.status === "Active"
  ).length;

  const highAlerts = alerts.filter(
    a => a.status === "Active" &&
      ["High", "Critical"].includes(a.severity)
  ).length;

  const riskClass =
    risk === "HIGH" ? "danger" :
    risk === "MEDIUM" ? "warning" :
    risk === "LOW" ? "safe" : "muted";

  const riskTone =
    risk === "HIGH" ? "risk-high" :
    risk === "MEDIUM" ? "risk-medium" :
    risk === "LOW" ? "risk-low" : "risk-none";

  const amplitude =
    risk === "HIGH" ? 1 : risk === "MEDIUM" ? 0.55 :
    risk === "LOW" ? 0.2 : 0.06;

  const needle =
    risk === "HIGH" ? 83.3 : risk === "MEDIUM" ? 50 :
    risk === "LOW" ? 16.7 : null;

  const riskWord =
    risk === "HIGH" ? "High" : risk === "MEDIUM" ? "Medium" :
    risk === "LOW" ? "Low" : "No data";

  const metrics = [
    {
      title: "Temperature",
      value: format(sensor?.temperature, " °C"),
      icon: Thermometer,
      tone: "orange"
    },
    {
      title: "Rain intensity",
      value: format(sensor?.rain_level),
      icon: CloudRain,
      tone: "blue"
    },
    {
      title: "Water distance",
      value: format(sensor?.distance, " cm"),
      icon: Waves,
      tone: "cyan"
    },
    {
      title: "Air quality",
      value: format(sensor?.air_quality),
      icon: Wind,
      tone: "violet"
    }
  ];

  async function submitReading(e: React.FormEvent) {
    e.preventDefault();

    try {
      const result = await api("/sensor-data", {
        method: "POST",
        body: JSON.stringify(sample)
      });

      setNotice(`Prediction completed: ${result.risk}`);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Submission failed");
    }
  }

  async function createAlert(e: React.FormEvent) {
    e.preventDefault();

    try {
      await api("/alerts", {
        method: "POST",
        body: JSON.stringify({
          type: alertForm.type,
          severity: alertForm.severity,
          location: alertForm.location,
          message: alertForm.message,
          channels: alertForm.sms ? ["SMS"] : []
        })
      });

      setNotice("Alert created successfully.");

      setAlertForm({
        type: "General",
        severity: "Moderate",
        location: "",
        message: "",
        sms: false
      });

      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create alert");
    }
  }

  async function resolveAlert(id?: string) {
    if (!id) return;

    try {
      await api(`/alerts/${encodeURIComponent(id)}/resolve`, {
        method: "PATCH"
      });

      setNotice("Alert resolved.");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not resolve alert");
    }
  }

  async function sendSMS(e: React.FormEvent) {
    e.preventDefault();

    try {
      const result = await api("/send-sms", {
        method: "POST",
        body: JSON.stringify({ message: smsMessage })
      });

      setNotice(
        result.success
          ? "SMS request completed."
          : "SMS could not be sent. Check Twilio configuration."
      );

      setSmsMessage("");
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : "SMS failed");
    }
  }

  const navigation = [
    { name: "Overview" as Page, icon: LayoutDashboard },
    { name: "Monitoring" as Page, icon: Activity },
    { name: "Alerts" as Page, icon: Bell },
    { name: "SMS Center" as Page, icon: MessageSquare }
  ];

  const timestamp = sensor?.timestamp
    ? new Date(sensor.timestamp).toLocaleString()
    : "No readings available";

  const pins = alerts.slice(0, 7).map((a, i) => ({
    alert: a,
    ...pinSpot(`${a.location}|${a.type}`),
    key: a.id || a._id || String(i)
  }));

  const metricStrip = (
    <section className="ledger" aria-label="Sensor readings">
      {metrics.map(metric => (
        <div className="reading" key={metric.title}>
          <metric.icon size={18} className={`r-icon ${metric.tone}`} />
          <p>{metric.title}</p>
          <h2>{metric.value}</h2>
        </div>
      ))}
    </section>
  );

  return (
    <div className="app-shell">
      <Contours variant="page" className="page-contours" />

      <header className="topbar">
        <div className="wordmark">
          <span className="stripes" aria-hidden="true" />
          <h2>Hazard<span>X</span></h2>
        </div>

        <nav className="tabs" aria-label="Sections">
          {navigation.map(item => (
            <button
              key={item.name}
              className={`tab ${page === item.name ? "active" : ""}`}
              aria-current={page === item.name ? "page" : undefined}
              onClick={() => setPage(item.name)}
            >
              <item.icon size={17} />
              <span>{item.name}</span>
              {item.name === "Alerts" && activeAlerts > 0 && (
                <b className="tab-count">{activeAlerts}</b>
              )}
            </button>
          ))}
        </nav>

        <div className="header-actions">
          <span className="live-status">
            <span className="online-dot" />
            Local server
          </span>

          <button
            className="refresh-btn"
            onClick={refresh}
            disabled={loading}
            aria-label="Refresh data"
          >
            <RefreshCw size={16} />
            <span>Refresh</span>
          </button>
        </div>
      </header>

      <main className="content">

        {error && (
          <div className="message error-message" role="alert">
            <AlertTriangle size={18} />
            {error}
            <button onClick={() => setError("")} aria-label="Dismiss">×</button>
          </div>
        )}

        {notice && (
          <div className="message success-message" role="status">
            <CheckCircle2 size={18} />
            {notice}
            <button onClick={() => setNotice("")} aria-label="Dismiss">×</button>
          </div>
        )}

        {page === "Overview" && (
          <>
            <section className={`hero ${riskTone}`}>
              <div className="risk-block">
                <p className="risk-kicker">Risk right now</p>
                <h1 className="risk-word">{riskWord}</h1>

                <div className="ruler" role="img" aria-label={`Risk level: ${riskWord}`}>
                  <div className="ruler-bar">
                    <span className="seg low" />
                    <span className="seg med" />
                    <span className="seg high" />
                    {needle != null && (
                      <span className="needle" style={{ left: `${needle}%` }} />
                    )}
                  </div>
                  <div className="ruler-labels">
                    <span>Low</span><span>Medium</span><span>High</span>
                  </div>
                </div>

                <p className="risk-meta">
                  Latest Random Forest prediction, read {timestamp}.
                </p>

                <div className="tally">
                  <div>
                    <b>{activeAlerts}</b>
                    <span>active alerts</span>
                  </div>
                  <div>
                    <b className={highAlerts > 0 ? "danger" : ""}>{highAlerts}</b>
                    <span>high or critical</span>
                  </div>
                </div>
              </div>

              <div className="map">
                <Contours variant="map" className="map-contours" />

                <div className="station" style={{ left: "50%", top: "48%" }}>
                  <span className="ring" /><span className="ring" /><span className="ring" />
                  <span className="station-dot" />
                  <span className="station-tag">Sensor station</span>
                </div>

                {pins.map((p, i) => (
                  <button
                    key={p.key}
                    className={`pin sev-${p.alert.severity.toLowerCase()} ${p.alert.status === "Active" ? "is-active" : ""}`}
                    style={{ left: `${p.x}%`, top: `${p.y}%`, animationDelay: `${-i * 1.3}s` }}
                    onClick={() => setPage("Alerts")}
                    aria-label={`${p.alert.type}, ${p.alert.severity}, ${p.alert.location}`}
                  >
                    <span className="pin-head" />
                    <span className="pin-label">
                      <b>{p.alert.type}</b> {p.alert.location}
                    </span>
                  </button>
                ))}

                <div className="map-legend">
                  <span><i className="k low" /> Low</span>
                  <span><i className="k mod" /> Moderate</span>
                  <span><i className="k high" /> High</span>
                </div>

                {pins.length === 0 && (
                  <p className="map-empty">No alerts to plot yet.</p>
                )}
              </div>
            </section>

            {metricStrip}

            <section className="lower-grid">
              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Weekly risk trend</h3>
                    <p>Average daily risk score</p>
                  </div>
                </div>

                <div className="chart">
                  {weekly.length > 0 ? (
                    <ResponsiveContainer width="100%" height="100%">
                      <AreaChart data={weekly}>
                        <defs>
                          <linearGradient id="riskFill" x1="0" y1="0" x2="0" y2="1">
                            <stop offset="0%" stopColor="#ff5b1f" stopOpacity={0.35} />
                            <stop offset="100%" stopColor="#ff5b1f" stopOpacity={0.02} />
                          </linearGradient>
                        </defs>

                        <CartesianGrid stroke="rgba(16,35,31,.12)" strokeDasharray="2 5" vertical={false} />
                        <XAxis dataKey="name" axisLine={false} tickLine={false} />
                        <YAxis domain={[0, 3]} axisLine={false} tickLine={false} width={26} />
                        <Tooltip
                          contentStyle={{
                            background: "rgba(255,255,255,.92)",
                            border: "1px solid rgba(16,35,31,.2)",
                            borderRadius: 12,
                            color: "#10231f"
                          }}
                        />

                        <Area
                          type="stepAfter"
                          dataKey="risk"
                          stroke="#e8460f"
                          strokeWidth={2.4}
                          fill="url(#riskFill)"
                        />
                      </AreaChart>
                    </ResponsiveContainer>
                  ) : (
                    <div className="empty-state">
                      No weekly readings available.
                    </div>
                  )}
                </div>
              </div>

              <div className="panel">
                <div className="panel-head">
                  <div>
                    <h3>Recent alerts</h3>
                    <p>Latest system notifications</p>
                  </div>
                  <button className="text-btn" onClick={() => setPage("Alerts")}>
                    All alerts <ChevronRight size={16} />
                  </button>
                </div>

                {alerts.slice(0, 5).map(alert => (
                  <div className="recent-alert" key={alert.id}>
                    <span className={`sev-dot sev-${alert.severity.toLowerCase()}`} />
                    <div>
                      <b>{alert.type}</b>
                      <small>{alert.location}</small>
                    </div>
                    <span className={`tag ${alert.severity.toLowerCase()}`}>
                      {alert.severity}
                    </span>
                  </div>
                ))}

                {alerts.length === 0 && (
                  <div className="empty-state">No alerts available.</div>
                )}
              </div>
            </section>
          </>
        )}

        {page === "Monitoring" && (
          <>
            <section className="page-title">
              <h1>Environmental monitoring</h1>
              <p>View readings and test the prediction model.</p>
            </section>

            {metricStrip}

            <div className="panel">
              <h3>Submit a test sensor reading</h3>
              <p>
                Send values to the Flask backend for a prediction.
                The reading is also stored in MongoDB when it is connected.
              </p>

              <form className="sensor-form" onSubmit={submitReading}>
                {Object.entries(sample).map(([key, value]) => (
                  <label key={key}>
                    {key.replaceAll("_", " ")}
                    <input
                      type="number"
                      value={value}
                      onChange={e =>
                        setSample(s => ({
                          ...s,
                          [key]: Number(e.target.value)
                        }))
                      }
                    />
                  </label>
                ))}

                <button className="primary-btn" type="submit">
                  <Activity size={17} />
                  Run prediction
                </button>
              </form>

              <div className={`assessment ${riskTone}`}>
                <span>Latest model prediction</span>
                <h2 className={riskClass}>{riskWord}</h2>
                <Seismograph amplitude={amplitude} />
                <small>{timestamp}</small>
              </div>
            </div>
          </>
        )}

        {page === "Alerts" && (
          <>
            <section className="page-title">
              <h1>Alert management</h1>
              <p>Create, monitor and resolve hazard alerts.</p>
            </section>

            <div className="panel">
              <h3>Create a new alert</h3>

              <form className="alert-form" onSubmit={createAlert}>
                <label>
                  Alert type
                  <select
                    value={alertForm.type}
                    onChange={e => setAlertForm(s => ({
                      ...s,
                      type: e.target.value
                    }))}
                  >
                    <option>General</option>
                    <option>Earthquake</option>
                    <option>Flood</option>
                    <option>Fire</option>
                    <option>Heavy Rain</option>
                    <option>Air Quality</option>
                  </select>
                </label>

                <label>
                  Severity
                  <select
                    value={alertForm.severity}
                    onChange={e => setAlertForm(s => ({
                      ...s,
                      severity: e.target.value
                    }))}
                  >
                    <option>Low</option>
                    <option>Moderate</option>
                    <option>High</option>
                    <option>Critical</option>
                  </select>
                </label>

                <label>
                  Location
                  <input
                    required
                    value={alertForm.location}
                    onChange={e => setAlertForm(s => ({
                      ...s,
                      location: e.target.value
                    }))}
                    placeholder="Enter location"
                  />
                </label>

                <label>
                  Message
                  <textarea
                    required
                    value={alertForm.message}
                    onChange={e => setAlertForm(s => ({
                      ...s,
                      message: e.target.value
                    }))}
                    placeholder="Describe the hazard..."
                  />
                </label>

                <label className="checkbox-label">
                  <input
                    type="checkbox"
                    checked={alertForm.sms}
                    onChange={e => setAlertForm(s => ({
                      ...s,
                      sms: e.target.checked
                    }))}
                  />
                  Send an SMS notification
                </label>

                <button className="primary-btn" type="submit">
                  <Bell size={17} />
                  Create alert
                </button>
              </form>
            </div>

            <div className="panel">
              <h3>Alert register</h3>

              {alerts.map(alert => (
                <div className="alert-row" key={alert.id}>
                  <div>
                    <b>{alert.type} · {alert.severity}</b>
                    <p>{alert.location} — {alert.message}</p>
                    <small>{alert.timestamp}</small>
                  </div>

                  <div>
                    <span className={`tag ${alert.status.toLowerCase()}`}>
                      {alert.status}
                    </span>

                    {alert.status === "Active" && (
                      <button
                        className="resolve-btn"
                        onClick={() => resolveAlert(alert.id)}
                      >
                        Resolve
                      </button>
                    )}
                  </div>
                </div>
              ))}

              {alerts.length === 0 && (
                <div className="empty-state">No alerts recorded.</div>
              )}
            </div>
          </>
        )}

        {page === "SMS Center" && (
          <>
            <section className="page-title">
              <h1>SMS notification center</h1>
              <p>Send operational messages through Twilio.</p>
            </section>

            <div className="panel">
              <h3>Send an SMS</h3>

              <form onSubmit={sendSMS}>
                <textarea
                  className="sms-input"
                  rows={5}
                  required
                  value={smsMessage}
                  onChange={e => setSmsMessage(e.target.value)}
                  placeholder="Write your notification..."
                  aria-label="SMS message"
                />

                <button className="primary-btn" type="submit">
                  <Send size={17} />
                  Send message
                </button>
              </form>
            </div>

            <div className="panel">
              <h3>SMS delivery log</h3>

              {smsLog.map((item, index) => (
                <div className="alert-row" key={item._id || index}>
                  <div>
                    <b>{item.alert_type}</b>
                    <p>{item.message}</p>
                    <small>{item.sent_at}</small>
                  </div>
                </div>
              ))}

              {smsLog.length === 0 && (
                <div className="empty-state">No SMS records available.</div>
              )}
            </div>
          </>
        )}

        <footer>
          <span>HazardX multi-hazard early warning</span>
          <span>Local development environment</span>
        </footer>

      </main>
    </div>
  );
}

export default App;
