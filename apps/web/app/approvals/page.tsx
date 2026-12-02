"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { API_BASE, readError } from "@/lib/api";
import { useLoadEffect } from "@/lib/use-load-effect";
import type { Project } from "@/lib/image-types";

type ApprovalStatus = "pending" | "approved" | "changes_requested" | "rejected";
type ApprovalDecision = Exclude<ApprovalStatus, "pending">;
type Asset = {
  id: string;
  project_id: string;
  file_name: string;
  content_type: string;
  size_bytes: number;
  created_at: string;
};
type QueueItem = {
  asset: Asset;
  status: ApprovalStatus;
  comment: string | null;
  reviewer_label: string | null;
  review_count: number;
  reviewed_at: string | null;
};
type ApprovalRecord = {
  id: string;
  status: ApprovalDecision;
  comment: string | null;
  reviewer_label: string | null;
  created_at: string;
};

const STATUS_LABELS: Record<ApprovalStatus, string> = {
  pending: "Pending review",
  approved: "Approved",
  changes_requested: "Changes requested",
  rejected: "Rejected",
};

export default function ApprovalDesk() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [mediaType, setMediaType] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [queue, setQueue] = useState<QueueItem[]>([]);
  const [reviewerLabel, setReviewerLabel] = useState("");
  const [comments, setComments] = useState<Record<string, string>>({});
  const [history, setHistory] = useState<Record<string, ApprovalRecord[]>>({});
  const [expandedAsset, setExpandedAsset] = useState("");
  const [loading, setLoading] = useState(true);
  const [busyAsset, setBusyAsset] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    async function loadProjects() {
      try {
        const response = await fetch(`${API_BASE}/api/v1/projects`);
        if (!response.ok) throw new Error(await readError(response));
        const data: Project[] = await response.json();
        setProjects(data);
        const remembered = localStorage.getItem("studio.activeProjectId");
        setProjectId(data.find((project) => project.id === remembered)?.id || data[0]?.id || "");
      } catch (err) {
        setError(err instanceof Error ? err.message : "Could not load projects.");
      }
    }
    void loadProjects();
  }, []);

  const loadQueue = useCallback(async () => {
    if (!projectId) {
      setQueue([]);
      setLoading(false);
      return;
    }
    setLoading(true);
    setError("");
    const params = new URLSearchParams({ media_type: mediaType, limit: "200" });
    if (statusFilter !== "all") params.set("status", statusFilter);
    try {
      const response = await fetch(
        `${API_BASE}/api/v1/projects/${projectId}/asset-approvals?${params}`,
      );
      if (!response.ok) throw new Error(await readError(response));
      setQueue(await response.json());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load the approval queue.");
    } finally {
      setLoading(false);
    }
  }, [mediaType, projectId, statusFilter]);

  useLoadEffect(loadQueue);

  async function reviewAsset(assetId: string, decision: ApprovalDecision) {
    setBusyAsset(assetId);
    setError("");
    setNotice("");
    try {
      const response = await fetch(
        `${API_BASE}/api/v1/projects/${projectId}/assets/${assetId}/approvals`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            decision,
            comment: comments[assetId]?.trim() || null,
            reviewer_label: reviewerLabel.trim() || null,
          }),
        },
      );
      if (!response.ok) throw new Error(await readError(response));
      setNotice(`${STATUS_LABELS[decision]} decision saved. The decision history is retained.`);
      setComments((current) => {
        const next = { ...current };
        delete next[assetId];
        return next;
      });
      setExpandedAsset("");
      setHistory((current) => {
        const next = { ...current };
        delete next[assetId];
        return next;
      });
      await loadQueue();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the approval decision.");
    } finally {
      setBusyAsset("");
    }
  }

  async function toggleHistory(assetId: string) {
    if (expandedAsset === assetId) {
      setExpandedAsset("");
      return;
    }
    setExpandedAsset(assetId);
    if (history[assetId]) return;
    try {
      const response = await fetch(
        `${API_BASE}/api/v1/projects/${projectId}/assets/${assetId}/approvals`,
      );
      if (!response.ok) throw new Error(await readError(response));
      const records: ApprovalRecord[] = await response.json();
      setHistory((current) => ({ ...current, [assetId]: records }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load review history.");
    }
  }

  function renderPreview(item: QueueItem) {
    const url = `${API_BASE}/api/v1/assets/${item.asset.id}/download`;
    if (item.asset.content_type.startsWith("image/")) {
      return <img src={url} alt={item.asset.file_name} loading="lazy" />;
    }
    if (item.asset.content_type.startsWith("audio/")) {
      return <audio controls preload="none" src={url} />;
    }
    if (item.asset.content_type.startsWith("video/")) {
      return <video controls preload="metadata" src={url} />;
    }
    return <p className="approval-unsupported">Preview not available for this media type.</p>;
  }

  const pendingCount = queue.filter((item) => item.status === "pending").length;
  const projectName =
    projects.find((project) => project.id === projectId)?.name || "Select a project";

  return (
    <main className="approval-shell">
      <header className="approval-topbar">
        <Link className="audio-brand" href="/">
          <span className="audio-brand-mark">A</span> AI ANIMATION <b>STUDIO</b>
        </Link>
        <nav>
          <Link href="/">Image desk</Link>
          <Link href="/audio">Voice desk</Link>
        </nav>
      </header>

      <section className="approval-heading">
        <div>
          <p className="audio-eyebrow">PRODUCTION DEPARTMENT / PHASE 03</p>
          <h1>
            Asset <span>approval</span>
          </h1>
          <p>Review visual and audio deliverables before they move into production.</p>
        </div>
        <label className="approval-project-picker">
          ACTIVE PROJECT
          <select
            value={projectId}
            onChange={(event) => {
              setProjectId(event.target.value);
              localStorage.setItem("studio.activeProjectId", event.target.value);
            }}
            disabled={projects.length === 0}
          >
            {projects.length === 0 && <option value="">No projects found</option>}
            {projects.map((project) => (
              <option key={project.id} value={project.id}>
                {project.name}
              </option>
            ))}
          </select>
          <small>{projectId || "Create a project in API docs first"}</small>
        </label>
      </section>

      {(error || notice) && (
        <div className={`approval-message ${error ? "is-error" : "is-success"}`}>
          {error || notice}
        </div>
      )}

      <section className="approval-toolbar">
        <div className="approval-count">
          <b>{pendingCount.toString().padStart(2, "0")}</b>
          <span>pending in current view</span>
        </div>
        <label>
          MEDIA
          <select value={mediaType} onChange={(event) => setMediaType(event.target.value)}>
            <option value="all">All media</option>
            <option value="image">Images</option>
            <option value="audio">Audio</option>
            <option value="video">Video</option>
          </select>
        </label>
        <label>
          STATUS
          <select value={statusFilter} onChange={(event) => setStatusFilter(event.target.value)}>
            <option value="all">All statuses</option>
            <option value="pending">Pending</option>
            <option value="approved">Approved</option>
            <option value="changes_requested">Changes requested</option>
            <option value="rejected">Rejected</option>
          </select>
        </label>
        <label>
          REVIEWER LABEL (OPTIONAL)
          <input
            value={reviewerLabel}
            onChange={(event) => setReviewerLabel(event.target.value)}
            maxLength={120}
            placeholder="e.g. Studio lead"
          />
        </label>
        <button onClick={() => void loadQueue()} disabled={loading}>
          ↻ Refresh
        </button>
      </section>

      <section className="approval-queue-heading">
        <div>
          <p className="audio-eyebrow">{projectName.toUpperCase()}</p>
          <h2>
            Review queue <span>{queue.length.toString().padStart(2, "0")}</span>
          </h2>
        </div>
        <p>Approvals are explicit and reversible; every new decision stays in the history.</p>
      </section>

      {loading ? (
        <div className="approval-empty">Loading assets…</div>
      ) : queue.length === 0 ? (
        <div className="approval-empty">
          No matching image, audio, or video assets in this view.
        </div>
      ) : (
        <section className="approval-grid">
          {queue.map((item) => (
            <article className="approval-card" key={item.asset.id}>
              <div className="approval-media">{renderPreview(item)}</div>
              <div className="approval-card-body">
                <div className="approval-card-heading">
                  <div>
                    <p className="audio-eyebrow">{item.asset.content_type}</p>
                    <h3>{item.asset.file_name}</h3>
                  </div>
                  <span className={`approval-status status-${item.status}`}>
                    {STATUS_LABELS[item.status]}
                  </span>
                </div>
                <p className="approval-meta">
                  {(item.asset.size_bytes / 1024 / 1024).toFixed(2)} MiB · Added{" "}
                  {new Date(item.asset.created_at).toLocaleString()}
                </p>
                {item.comment && <p className="approval-latest-comment">“{item.comment}”</p>}
                <div className="approval-review-form">
                  <label>
                    REVIEW NOTE
                    <textarea
                      value={comments[item.asset.id] || ""}
                      onChange={(event) =>
                        setComments((current) => ({
                          ...current,
                          [item.asset.id]: event.target.value,
                        }))
                      }
                      maxLength={2000}
                      rows={2}
                      placeholder="Why is this approved or what needs to change?"
                    />
                  </label>
                  <div className="approval-actions">
                    <button
                      type="button"
                      className="action-approve"
                      disabled={busyAsset === item.asset.id}
                      onClick={() => void reviewAsset(item.asset.id, "approved")}
                    >
                      Approve
                    </button>
                    <button
                      type="button"
                      className="action-revise"
                      disabled={busyAsset === item.asset.id}
                      onClick={() => void reviewAsset(item.asset.id, "changes_requested")}
                    >
                      Request changes
                    </button>
                    <button
                      type="button"
                      className="action-reject"
                      disabled={busyAsset === item.asset.id}
                      onClick={() => void reviewAsset(item.asset.id, "rejected")}
                    >
                      Reject
                    </button>
                  </div>
                </div>
                <button
                  className="approval-history-toggle"
                  onClick={() => void toggleHistory(item.asset.id)}
                >
                  {expandedAsset === item.asset.id ? "Hide" : "Show"} decision history (
                  {item.review_count})
                </button>
                {expandedAsset === item.asset.id && (
                  <div className="approval-history">
                    {(history[item.asset.id] || []).length === 0 ? (
                      <p>No decisions recorded yet.</p>
                    ) : (
                      (history[item.asset.id] || []).map((record) => (
                        <div key={record.id}>
                          <b>{STATUS_LABELS[record.status]}</b>
                          <time>{new Date(record.created_at).toLocaleString()}</time>
                          {record.reviewer_label && <span>{record.reviewer_label}</span>}
                          {record.comment && <p>{record.comment}</p>}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </article>
          ))}
        </section>
      )}
      <footer className="audio-footer">
        <span>AI ANIMATION STUDIO</span>
        <span>HUMAN APPROVAL GATE</span>
        <span>API: {API_BASE}</span>
      </footer>
    </main>
  );
}
