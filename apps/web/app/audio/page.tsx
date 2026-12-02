"use client";

import Link from "next/link";
import { useCallback, useMemo, useState } from "react";
import type { FormEvent } from "react";
import { API_BASE, readError } from "@/lib/api";
import { useLoadEffect } from "@/lib/use-load-effect";
import type { Project } from "@/lib/image-types";

type TTSProvider = {
  name: string;
  configured: boolean;
  available: boolean;
  default_voice: string | null;
  voices: string[];
};
type SpeechGeneration = {
  id: string;
  project_id: string;
  asset_id: string;
  text: string;
  provider: string;
  voice: string;
  length_scale: number;
  created_at: string;
};

export default function AudioDesk() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [provider, setProvider] = useState<TTSProvider | null>(null);
  const [voice, setVoice] = useState("");
  const [text, setText] = useState("");
  const [lengthScale, setLengthScale] = useState(1);
  const [history, setHistory] = useState<SpeechGeneration[]>([]);
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const projectName = useMemo(
    () => projects.find((project) => project.id === projectId)?.name || "Select a project",
    [projects, projectId],
  );
  const latest = history[0];
  const audioUrl = (assetId: string) => `${API_BASE}/api/v1/assets/${assetId}/download`;

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [projectsResponse, providersResponse] = await Promise.all([
        fetch(`${API_BASE}/api/v1/projects`),
        fetch(`${API_BASE}/api/v1/tts-providers`),
      ]);
      if (!projectsResponse.ok) throw new Error(await readError(projectsResponse));
      if (!providersResponse.ok) throw new Error(await readError(providersResponse));
      const projectData: Project[] = await projectsResponse.json();
      const providerData: TTSProvider[] = await providersResponse.json();
      const piper = providerData.find((item) => item.name === "piper") || null;
      setProjects(projectData);
      setProvider(piper);
      setProjectId((current) => {
        const remembered = localStorage.getItem("studio.activeProjectId");
        return (
          current ||
          projectData.find((project) => project.id === remembered)?.id ||
          projectData[0]?.id ||
          ""
        );
      });
      setVoice((current) => current || piper?.default_voice || piper?.voices[0] || "");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not connect to the API.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadHistory = useCallback(async () => {
    if (!projectId) {
      setHistory([]);
      return;
    }
    try {
      const response = await fetch(
        `${API_BASE}/api/v1/projects/${projectId}/speech-generations?limit=50`,
      );
      if (!response.ok) throw new Error(await readError(response));
      setHistory(await response.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load speech history.");
    }
  }, [projectId]);

  useLoadEffect(loadWorkspace);
  useLoadEffect(loadHistory);

  async function generateSpeech(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectId || !provider?.available || !voice || !text.trim()) return;
    setBusy(true);
    setError("");
    setNotice("Piper is synthesizing locally. Longer scripts can take a little while.");
    try {
      const response = await fetch(`${API_BASE}/api/v1/projects/${projectId}/speech-generations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          text: text.trim(),
          provider: provider.name,
          voice,
          length_scale: lengthScale,
        }),
      });
      if (!response.ok) throw new Error(await readError(response));
      setText("");
      setNotice("Audio generated and saved to this project.");
      await loadHistory();
    } catch (err) {
      setNotice("");
      setError(err instanceof Error ? err.message : "Audio generation failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="audio-shell">
      <header className="audio-topbar">
        <Link className="audio-brand" href="/">
          <span className="audio-brand-mark">A</span> AI ANIMATION <b>STUDIO</b>
        </Link>
        <nav className="audio-nav-links">
          <Link className="audio-back-link" href="/approvals">
            Approvals
          </Link>
          <Link className="audio-back-link" href="/">
            Image desk
          </Link>
        </nav>
      </header>

      <section className="audio-heading">
        <div>
          <p className="audio-eyebrow">PRODUCTION DEPARTMENT / PHASE 03</p>
          <h1>
            Voice <span>desk</span>
          </h1>
          <p>Turn dialogue or narration into a WAV asset saved with its project.</p>
        </div>
        <label className="audio-project-picker">
          ACTIVE PROJECT
          <select
            value={projectId}
            onChange={(event) => {
              setProjectId(event.target.value);
              localStorage.setItem("studio.activeProjectId", event.target.value);
            }}
            disabled={loading || projects.length === 0}
          >
            {projects.length === 0 && <option value="">No projects found</option>}
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name} · {project.id.slice(0, 8)}
              </option>
            ))}
          </select>
          <small>{projectId || "Create a project in API docs first"}</small>
        </label>
      </section>

      {(error || notice) && (
        <div className={`audio-message ${error ? "audio-error" : "audio-success"}`} role="status">
          {error || notice}
        </div>
      )}

      <section className="audio-work-grid">
        <form className="audio-panel audio-form" onSubmit={generateSpeech}>
          <div className="audio-panel-title">
            <div>
              <p className="audio-eyebrow">LOCAL TEXT TO SPEECH</p>
              <h2>Generate dialogue</h2>
            </div>
            <span className="audio-provider-pill">PIPER / CPU</span>
          </div>
          <label className="audio-field">
            SCRIPT TEXT
            <textarea
              value={text}
              onChange={(event) => setText(event.target.value)}
              maxLength={10000}
              rows={10}
              placeholder="Paste a line of dialogue or a narration passage…"
              required
            />
            <small>{text.length.toLocaleString()} / 10,000 characters</small>
          </label>
          <div className="audio-controls">
            <label className="audio-field">
              VOICE
              <select
                value={voice}
                onChange={(event) => setVoice(event.target.value)}
                disabled={!provider?.voices.length}
              >
                {provider?.voices.map((item) => (
                  <option key={item} value={item}>
                    {item}
                  </option>
                ))}
              </select>
            </label>
            <label className="audio-field">
              SPEED <span>{(1 / lengthScale).toFixed(2)}×</span>
              <input
                type="range"
                min="0.5"
                max="2"
                step="0.05"
                value={lengthScale}
                onChange={(event) => setLengthScale(Number(event.target.value))}
              />
            </label>
          </div>
          {!provider?.available && (
            <div className="audio-setup-note">
              Piper is not running yet. Start the optional TTS service after reviewing the selected
              voice model, then refresh this page.
            </div>
          )}
          <button
            className="audio-submit"
            type="submit"
            disabled={
              busy || loading || !projectId || !provider?.available || !voice || !text.trim()
            }
          >
            {busy ? (
              <>
                <span className="audio-spinner" /> Generating audio…
              </>
            ) : (
              <>
                Generate WAV <span>↗</span>
              </>
            )}
          </button>
          <p className="audio-cost-note">
            Runs locally on CPU. No cloud TTS quota or image-provider calls.
          </p>
        </form>

        <section className="audio-panel audio-preview">
          <div className="audio-panel-title">
            <div>
              <p className="audio-eyebrow">LATEST PROJECT AUDIO</p>
              <h2>{latest ? latest.voice : "Audio preview"}</h2>
            </div>
            <span className="audio-state-pill">{latest ? "SAVED" : "AWAITING AUDIO"}</span>
          </div>
          <div className="audio-preview-content">
            {latest ? (
              <>
                <div className="audio-wave-mark">♫</div>
                <p className="audio-transcript">“{latest.text}”</p>
                <audio controls preload="none" src={audioUrl(latest.asset_id)} />
                <a className="audio-download" href={audioUrl(latest.asset_id)}>
                  Download WAV ↗
                </a>
              </>
            ) : (
              <div className="audio-empty">
                <span>♫</span>
                <b>Your first voice track starts here</b>
                <p>Generate a line to preview and save audio to {projectName}.</p>
              </div>
            )}
          </div>
        </section>
      </section>

      <section className="audio-history-section">
        <div className="audio-history-title">
          <div>
            <p className="audio-eyebrow">PROJECT ASSETS</p>
            <h2>
              Voice library <span>{history.length.toString().padStart(2, "0")}</span>
            </h2>
          </div>
          <button onClick={() => void loadHistory()} disabled={loading}>
            ↻ Refresh
          </button>
        </div>
        {history.length === 0 ? (
          <div className="audio-empty-history">
            {loading ? "Loading audio history…" : "No speech generations for this project yet."}
          </div>
        ) : (
          <div className="audio-history-list">
            {history.map((item) => (
              <article className="audio-history-item" key={item.id}>
                <div className="audio-track-mark">♫</div>
                <div className="audio-track-copy">
                  <b>{item.voice}</b>
                  <p>{item.text}</p>
                  <time>{new Date(item.created_at).toLocaleString()}</time>
                </div>
                <audio controls preload="none" src={audioUrl(item.asset_id)} />
                <a href={audioUrl(item.asset_id)} aria-label="Download audio">
                  ↓
                </a>
              </article>
            ))}
          </div>
        )}
      </section>
      <footer className="audio-footer">
        <span>AI ANIMATION STUDIO</span>
        <span>VOICE DEVELOPMENT WORKSPACE</span>
        <span>API: {API_BASE}</span>
      </footer>
    </main>
  );
}
