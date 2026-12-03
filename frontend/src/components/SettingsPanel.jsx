import { useState } from "react";
import {
  createAlertRule,
  createCamera,
  deleteAlertRule,
  updateAlertRule,
  updateCameraConfig,
} from "../api/client";
import SystemHealthPanel from "./SystemHealthPanel";

function configToForm(cameraConfig) {
  return {
    x1_ratio: cameraConfig?.line?.x1_ratio ?? 0.0,
    y1_ratio: cameraConfig?.line?.y1_ratio ?? 0.55,
    x2_ratio: cameraConfig?.line?.x2_ratio ?? 1.0,
    y2_ratio: cameraConfig?.line?.y2_ratio ?? 0.55,
    dir_in: cameraConfig?.direction_names?.in ?? "in",
    dir_out: cameraConfig?.direction_names?.out ?? "out",
    anchor: cameraConfig?.anchor ?? "bottom_center",
    min_track_age: cameraConfig?.min_track_age ?? 4,
    min_frames_per_side: cameraConfig?.min_frames_per_side ?? 2,
    speed_enabled: Boolean(cameraConfig?.speed_calibration?.enabled),
    line2_y_ratio: cameraConfig?.speed_calibration?.line2_y_ratio ?? 0.75,
    distance_meters: cameraConfig?.speed_calibration?.distance_meters ?? 15.0,
  };
}

export default function SettingsPanel({
  cameraId,
  cameras,
  cameraConfig,
  alertsData,
  systemHealth,
  onSaved,
}) {
  const [prevCfg, setPrevCfg] = useState(cameraConfig);
  const [lineForm, setLineForm] = useState(() => configToForm(cameraConfig));
  const [saveMsg, setSaveMsg] = useState("");
  const [newRule, setNewRule] = useState({ name: "", rule_type: "high_flow_rate", threshold: 25 });
  const [newCam, setNewCam] = useState({ camera_id: "", name: "", location: "" });

  if (cameraConfig !== prevCfg) {
    setPrevCfg(cameraConfig);
    setLineForm(configToForm(cameraConfig));
  }

  const handleSaveLine = async (e) => {
    e.preventDefault();
    setSaveMsg("Saving...");
    try {
      await updateCameraConfig(cameraId, {
        line: {
          x1_ratio: Number(lineForm.x1_ratio),
          y1_ratio: Number(lineForm.y1_ratio),
          x2_ratio: Number(lineForm.x2_ratio),
          y2_ratio: Number(lineForm.y2_ratio),
        },
        direction_names: { in: lineForm.dir_in, out: lineForm.dir_out },
        anchor: lineForm.anchor,
        min_track_age: Number(lineForm.min_track_age),
        min_frames_per_side: Number(lineForm.min_frames_per_side),
        speed_calibration: {
          enabled: Boolean(lineForm.speed_enabled),
          line2_y_ratio: Number(lineForm.line2_y_ratio),
          distance_meters: Number(lineForm.distance_meters),
        },
      });
      setSaveMsg("Saved and synced to pipeline config.");
      onSaved?.();
    } catch (err) {
      setSaveMsg(err?.response?.data?.error?.message || "Failed saving configuration");
    }
  };

  const handleAddRule = async (e) => {
    e.preventDefault();
    if (!newRule.name.trim()) return;
    await createAlertRule({
      name: newRule.name.trim(),
      rule_type: newRule.rule_type,
      threshold: Number(newRule.threshold),
      enabled: true,
    });
    setNewRule({ name: "", rule_type: "high_flow_rate", threshold: 25 });
    onSaved?.();
  };

  const handleAddCamera = async (e) => {
    e.preventDefault();
    if (!newCam.camera_id.trim() || !newCam.name.trim()) return;
    await createCamera({
      camera_id: newCam.camera_id.trim(),
      name: newCam.name.trim(),
      location: newCam.location.trim(),
    });
    setNewCam({ camera_id: "", name: "", location: "" });
    onSaved?.();
  };

  const rules = alertsData?.rules || [];

  return (
    <div className="settings-grid">
      <SystemHealthPanel health={systemHealth} />

      <article className="panel">
        <div className="panel-head">
          <h2>Counting Line & Speed Calibration ({cameraId})</h2>
          <span className="mono muted">LIVE CONFIG API</span>
        </div>

        <form className="settings-form" onSubmit={handleSaveLine}>
          <div className="form-row-4">
            <label>
              <span className="tile-label">X1 RATIO</span>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={lineForm.x1_ratio}
                onChange={(e) => setLineForm((f) => ({ ...f, x1_ratio: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">Y1 RATIO</span>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={lineForm.y1_ratio}
                onChange={(e) => setLineForm((f) => ({ ...f, y1_ratio: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">X2 RATIO</span>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={lineForm.x2_ratio}
                onChange={(e) => setLineForm((f) => ({ ...f, x2_ratio: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">Y2 RATIO</span>
              <input
                type="number"
                step="0.05"
                min="0"
                max="1"
                value={lineForm.y2_ratio}
                onChange={(e) => setLineForm((f) => ({ ...f, y2_ratio: e.target.value }))}
              />
            </label>
          </div>

          <div className="form-row-4">
            <label>
              <span className="tile-label">IN LABEL</span>
              <input
                type="text"
                value={lineForm.dir_in}
                onChange={(e) => setLineForm((f) => ({ ...f, dir_in: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">OUT LABEL</span>
              <input
                type="text"
                value={lineForm.dir_out}
                onChange={(e) => setLineForm((f) => ({ ...f, dir_out: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">ANCHOR</span>
              <select
                value={lineForm.anchor}
                onChange={(e) => setLineForm((f) => ({ ...f, anchor: e.target.value }))}
              >
                <option value="bottom_center">Bottom Center</option>
                <option value="centroid">Centroid</option>
              </select>
            </label>
            <label>
              <span className="tile-label">MIN TRACK AGE</span>
              <input
                type="number"
                min="1"
                max="60"
                value={lineForm.min_track_age}
                onChange={(e) => setLineForm((f) => ({ ...f, min_track_age: e.target.value }))}
              />
            </label>
          </div>

          <div className="form-row-4">
            <label>
              <span className="tile-label">MIN FRAMES / SIDE</span>
              <input
                type="number"
                min="1"
                max="30"
                value={lineForm.min_frames_per_side}
                onChange={(e) => setLineForm((f) => ({ ...f, min_frames_per_side: e.target.value }))}
              />
            </label>
            <label className="checkbox-field">
              <span className="tile-label">SPEED ESTIMATE (2-LINE)</span>
              <input
                type="checkbox"
                checked={lineForm.speed_enabled}
                onChange={(e) => setLineForm((f) => ({ ...f, speed_enabled: e.target.checked }))}
              />
            </label>
            <label>
              <span className="tile-label">LINE 2 Y RATIO</span>
              <input
                type="number"
                step="0.05"
                min="0.05"
                max="0.95"
                value={lineForm.line2_y_ratio}
                onChange={(e) => setLineForm((f) => ({ ...f, line2_y_ratio: e.target.value }))}
              />
            </label>
            <label>
              <span className="tile-label">DISTANCE (METERS)</span>
              <input
                type="number"
                step="0.5"
                min="1"
                max="200"
                value={lineForm.distance_meters}
                onChange={(e) => setLineForm((f) => ({ ...f, distance_meters: e.target.value }))}
              />
            </label>
          </div>

          <div className="form-actions">
            <button type="submit" className="ctrl-btn">
              SAVE PIPELINE CONFIG
            </button>
            {saveMsg && <span className="mono muted">{saveMsg}</span>}
          </div>
        </form>
      </article>

      <article className="panel">
        <div className="panel-head">
          <h2>Alert Rules</h2>
          <span className="mono muted">{rules.length} CONFIGURED</span>
        </div>

        <div className="rules-list">
          {rules.map((rule) => (
            <div key={rule.id} className="rule-item">
              <div>
                <strong>{rule.name}</strong>
                <div className="mono muted">
                  {rule.rule_type} · threshold: {rule.threshold}
                </div>
              </div>
              <div className="rule-actions">
                <button
                  type="button"
                  className="mini-btn"
                  onClick={async () => {
                    await updateAlertRule(rule.id, { enabled: !rule.enabled });
                    onSaved?.();
                  }}
                >
                  {rule.enabled ? "ENABLED" : "DISABLED"}
                </button>
                <button
                  type="button"
                  className="mini-btn"
                  onClick={async () => {
                    await deleteAlertRule(rule.id);
                    onSaved?.();
                  }}
                >
                  DEL
                </button>
              </div>
            </div>
          ))}
        </div>

        <form className="inline-add-form" onSubmit={handleAddRule}>
          <input
            type="text"
            placeholder="Rule name"
            value={newRule.name}
            onChange={(e) => setNewRule((r) => ({ ...r, name: e.target.value }))}
          />
          <select
            value={newRule.rule_type}
            onChange={(e) => setNewRule((r) => ({ ...r, rule_type: e.target.value }))}
          >
            <option value="high_flow_rate">High Flow (veh/min)</option>
            <option value="feed_stalled">Feed Stalled (min)</option>
            <option value="detector_offline">Detector Lost (sec)</option>
          </select>
          <input
            type="number"
            step="1"
            min="1"
            value={newRule.threshold}
            onChange={(e) => setNewRule((r) => ({ ...r, threshold: e.target.value }))}
          />
          <button type="submit" className="mini-btn">
            ADD RULE
          </button>
        </form>
      </article>

      <article className="panel">
        <div className="panel-head">
          <h2>Cameras Registry</h2>
          <span className="mono muted">{cameras.length} CAMERAS</span>
        </div>

        <div className="rules-list">
          {cameras.map((cam) => (
            <div key={cam.camera_id} className="rule-item">
              <div>
                <strong className="mono">{cam.camera_id}</strong> - {cam.name}
                <div className="mono muted">
                  {cam.location || "No location"} · {cam.event_count ?? 0} events
                </div>
              </div>
              <span className="count-tag mono">{cam.rtsp_output_path || "annotated"}</span>
            </div>
          ))}
        </div>

        <form className="inline-add-form" onSubmit={handleAddCamera}>
          <input
            type="text"
            placeholder="cam_2"
            value={newCam.camera_id}
            onChange={(e) => setNewCam((c) => ({ ...c, camera_id: e.target.value }))}
          />
          <input
            type="text"
            placeholder="Camera name"
            value={newCam.name}
            onChange={(e) => setNewCam((c) => ({ ...c, name: e.target.value }))}
          />
          <input
            type="text"
            placeholder="Location"
            value={newCam.location}
            onChange={(e) => setNewCam((c) => ({ ...c, location: e.target.value }))}
          />
          <button type="submit" className="mini-btn">
            ADD CAMERA
          </button>
        </form>
      </article>
    </div>
  );
}
