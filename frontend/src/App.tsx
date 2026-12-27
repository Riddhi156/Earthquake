
import { useCallback, useEffect, useState } from "react";
import {
  Activity, AlertTriangle, Bell, CheckCircle2, ChevronRight,
  CloudRain, Gauge, LayoutDashboard, Menu, MessageSquare,
  RefreshCw, Send, Shield, Thermometer, Waves, Wind, X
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

function App() {
  const [page, setPage] = useState<Page>("Overview");
  const [sensor, setSensor] = useState<Sensor | null>(null);
  const [weekly, setWeekly] = useState<any[]>([]);
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [smsLog, setSmsLog] = useState<any[]>([]);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [mobileMenu, setMobileMenu] = useState(false);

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

  const metrics = [
    {
      title: "Temperature",
      value: format(sensor?.temperature, " °C"),
      icon: Thermometer,
      tone: "orange"
    },
    {
      title: "Rain Intensity",
      value: format(sensor?.rain_level),
      icon: CloudRain,
      tone: "blue"
    },
    {
      title: "Water Distance",
      value: format(sensor?.distance, " cm"),
      icon: Waves,
      tone: "cyan"
    },
    {
      title: "Air Quality",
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

  return (
    <div className="app-shell">

      <aside className={`sidebar ${mobileMenu ? "sidebar-open" : ""}`}>
        <div className="brand">
          <div className="brand-icon">
            <Shield size={23} />
          </div>

          <div>
            <h2>HAZARD<span>X</span></h2>
            <small>EARLY WARNING SYSTEM</small>
          </div>

          <button
            className="mobile-close"
            onClick={() => setMobileMenu(false)}
          >
            <X />
          </button>
        </div>

        <p className="nav-heading">WORKSPACE</p>

        <nav>
          {navigation.map(item => (
            <button
              key={item.name}
              className={`nav-item ${page === item.name ? "active" : ""}`}
              onClick={() => {
                setPage(item.name);
                setMobileMenu(false);
              }}
            >
              <item.icon size={19} />
              {item.name}

              {item.name === "Alerts" && activeAlerts > 0 && (
                <span className="nav-count">{activeAlerts}</span>
              )}
            </button>
          ))}
        </nav>

        <div className="sidebar-status">
          <span className="online-dot" />
          <div>
            <b>System Monitor</b>
            <small>Local instance</small>
          </div>
        </div>
      </aside>

      <main className="main-area">

        <header className="topbar">
          <div className="header-title">
            <button
              className="mobile-menu"
              onClick={() => setMobileMenu(true)}
            >
              <Menu />
            </button>

            <div>
              <small>DISASTER INTELLIGENCE PLATFORM</small>
              <h1>{page}</h1>
            </div>
          </div>

          <div className="header-actions">
            <span className="live-status">
              <span className="online-dot" />
              LOCAL SERVER
            </span>

            <button
              className="refresh-btn"
              onClick={refresh}
              disabled={loading}
            >
              <RefreshCw size={16} />
              Refresh
            </button>
          </div>
        </header>

        <div className="content">

          {error && (
            <div className="message error-message">
              <AlertTriangle size={18} />
              {error}
              <button onClick={() => setError("")}>×</button>
            </div>
          )}

          {notice && (
            <div className="message success-message">
              <CheckCircle2 size={18} />
              {notice}
              <button onClick={() => setNotice("")}>×</button>
            </div>
          )}

          {page === "Overview" && (
            <>
              <section className="welcome">
                <div>
                  <small>COMMAND OVERVIEW</small>
                  <h2>Monitoring at a glance</h2>
                  <p>
                    Monitor environmental conditions and machine-learning
                    hazard predictions.
                  </p>
                </div>

                <div className="last-update">
                  LAST READING
                  <b>{timestamp}</b>
                </div>
              </section>

              <section className="summary-grid">
                <div className="summary-card">
                  <span>MODEL RISK LEVEL</span>
                  <Gauge size={20} />
                  <h2 className={riskClass}>{risk}</h2>
                  <p>Latest Random Forest prediction</p>
                </div>

                <div className="summary-card">
                  <span>ACTIVE ALERTS</span>
                  <Bell size={20} />
                  <h2>{activeAlerts}</h2>
                  <p>Currently active alerts</p>
                </div>

                <div className="summary-card">
                  <span>HIGH PRIORITY</span>
                  <AlertTriangle size={20} />
                  <h2 className="danger">{highAlerts}</h2>
                  <p>High and critical alerts</p>
                </div>
              </section>

              <section className="section-heading">
                <div>
                  <h3>Live sensor readings</h3>
                  <p>Latest environmental measurements</p>
                </div>

                <button
                  className="text-btn"
                  onClick={() => setPage("Monitoring")}
                >
                  View monitoring <ChevronRight size={16} />
                </button>
              </section>

              <section className="metric-grid">
                {metrics.map(metric => (
                  <div className="metric-card" key={metric.title}>
                    <div className={`metric-icon ${metric.tone}`}>
                      <metric.icon size={21} />
                    </div>

                    <p>{metric.title}</p>
                    <h2>{metric.value}</h2>
                  </div>
                ))}
              </section>

              <section className="lower-grid">
                <div className="panel">
                  <h3>Weekly Risk Trend</h3>
                  <p>Average daily risk score</p>

                  <div className="chart">
                    {weekly.length > 0 ? (
                      <ResponsiveContainer width="100%" height="100%">
                        <AreaChart data={weekly}>
                          <defs>
                            <linearGradient id="riskFill" x1="0" y1="0" x2="0" y2="1">
                              <stop offset="0%" stopColor="#21a993" stopOpacity={0.3} />
                              <stop offset="100%" stopColor="#21a993" stopOpacity={0.02} />
                            </linearGradient>
                          </defs>

                          <CartesianGrid strokeDasharray="3 3" vertical={false} />
                          <XAxis dataKey="name" />
                          <YAxis domain={[0, 3]} />
                          <Tooltip />

                          <Area
                            dataKey="risk"
                            stroke="#21a993"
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
                  <h3>Recent Alerts</h3>
                  <p>Latest system notifications</p>

                  {alerts.slice(0, 5).map(alert => (
                    <div className="recent-alert" key={alert.id}>
                      <span className="online-dot" />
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
              <section className="welcome">
                <div>
                  <small>SENSOR INTELLIGENCE</small>
                  <h2>Environmental Monitoring</h2>
                  <p>View readings and test the prediction model.</p>
                </div>
              </section>

              <section className="metric-grid">
                {metrics.map(metric => (
                  <div className="metric-card" key={metric.title}>
                    <div className={`metric-icon ${metric.tone}`}>
                      <metric.icon size={21} />
                    </div>
                    <p>{metric.title}</p>
                    <h2>{metric.value}</h2>
                  </div>
                ))}
              </section>

              <div className="panel">
                <h3>Submit Test Sensor Reading</h3>
                <p>
                  Submit sensor values to the Flask backend for prediction.
                  This will also attempt to store the reading in MongoDB.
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
                    Run Prediction
                  </button>
                </form>

                <div className="assessment">
                  <span>Latest model prediction</span>
                  <h2 className={riskClass}>{risk}</h2>
                  <small>{timestamp}</small>
                </div>
              </div>
            </>
          )}

          {page === "Alerts" && (
            <>
              <section className="welcome">
                <div>
                  <small>INCIDENT RESPONSE</small>
                  <h2>Alert Management</h2>
                  <p>Create, monitor and resolve hazard alerts.</p>
                </div>
              </section>

              <div className="panel">
                <h3>Create New Alert</h3>

                <form className="alert-form" onSubmit={createAlert}>
                  <label>
                    Alert Type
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
                    Send SMS notification
                  </label>

                  <button className="primary-btn" type="submit">
                    <Bell size={17} />
                    Create Alert
                  </button>
                </form>
              </div>

              <div className="panel">
                <h3>Alert Register</h3>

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
              <section className="welcome">
                <div>
                  <small>COMMUNICATIONS</small>
                  <h2>SMS Notification Center</h2>
                  <p>Send operational messages through Twilio.</p>
                </div>
              </section>

              <div className="panel">
                <h3>Send SMS</h3>

                <form onSubmit={sendSMS}>
                  <textarea
                    className="sms-input"
                    rows={5}
                    required
                    value={smsMessage}
                    onChange={e => setSmsMessage(e.target.value)}
                    placeholder="Write your notification..."
                  />

                  <button className="primary-btn" type="submit">
                    <Send size={17} />
                    Send Message
                  </button>
                </form>
              </div>

              <div className="panel">
                <h3>SMS Delivery Log</h3>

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
            HAZARDX · MULTI-HAZARD EARLY WARNING SYSTEM
            <span>LOCAL DEVELOPMENT ENVIRONMENT</span>
          </footer>

        </div>
      </main>

      {mobileMenu && (
        <div
          className="scrim"
          onClick={() => setMobileMenu(false)}
        />
      )}
    </div>
  );
}

export default App;
