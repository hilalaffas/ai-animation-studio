"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import type { ChangeEvent, FormEvent } from "react";
import { API_BASE, readError } from "@/lib/api";
import type {
  Asset,
  CharacterOption,
  CharacterSheetRecord,
  HistoryItem,
  Project,
  Provider,
} from "@/lib/image-types";
import { ImageLibrary } from "./components/image-library";
import { ImageWorkspace } from "./components/image-workspace";
export default function ImageDesk() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [projectId, setProjectId] = useState("");
  const [providers, setProviders] = useState<Provider[]>([]);
  const [providerName, setProviderName] = useState("");
  const [model, setModel] = useState("");
  const [mode, setMode] = useState<"generate" | "upload">("generate");
  const [prompt, setPrompt] = useState("");
  const [notes, setNotes] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [uploadProvider, setUploadProvider] = useState("Gemini Web");
  const [uploadModel, setUploadModel] = useState("");
  const [history, setHistory] = useState<HistoryItem[]>([]);
  const [assets, setAssets] = useState<Asset[]>([]);
  const [characterOptions, setCharacterOptions] = useState<CharacterOption[]>([]);
  const [characterKey, setCharacterKey] = useState("");
  const [busy, setBusy] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const selectedProvider = providers.find((item) => item.name === providerName);
  const selectedCharacter = characterOptions.find((item) => item.key === characterKey);
  const activeImage = history[0];
  const activeAsset = assets.find((asset) => asset.id === activeImage?.asset_id);
  const imageUrl = (assetId: string) => `${API_BASE}/api/v1/assets/${assetId}/download`;

  const loadWorkspace = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [projectResponse, providerResponse] = await Promise.all([
        fetch(`${API_BASE}/api/v1/projects`),
        fetch(`${API_BASE}/api/v1/image-providers`),
      ]);
      if (!projectResponse.ok) throw new Error(await readError(projectResponse));
      if (!providerResponse.ok) throw new Error(await readError(providerResponse));
      const projectData: Project[] = await projectResponse.json();
      const providerData: Provider[] = await providerResponse.json();
      setProjects(projectData);
      setProviders(providerData);
      const rememberedProject = localStorage.getItem("studio.activeProjectId");
      setProjectId(
        (current) =>
          current ||
          projectData.find((project) => project.id === rememberedProject)?.id ||
          projectData[0]?.id ||
          "",
      );
      const preferred = providerData.find((item) => item.is_default) || providerData[0];
      if (preferred) {
        setProviderName((current) => current || preferred.name);
        setModel((current) => current || preferred.default_model || preferred.models[0] || "");
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not connect to the API.");
    } finally {
      setLoading(false);
    }
  }, []);

  const loadHistory = useCallback(async () => {
    if (!projectId) {
      setHistory([]);
      setAssets([]);
      return;
    }
    try {
      const [generationResponse, uploadResponse, assetResponse, sheetsResponse] = await Promise.all(
        [
          fetch(`${API_BASE}/api/v1/projects/${projectId}/image-generations?limit=50`),
          fetch(`${API_BASE}/api/v1/projects/${projectId}/image-uploads`),
          fetch(`${API_BASE}/api/v1/projects/${projectId}/assets`),
          fetch(`${API_BASE}/api/v1/projects/${projectId}/character-sheets`),
        ],
      );
      for (const response of [generationResponse, uploadResponse, assetResponse, sheetsResponse]) {
        if (!response.ok) throw new Error(await readError(response));
      }
      const [generations, uploads, assetData, sheetData] = await Promise.all([
        generationResponse.json(),
        uploadResponse.json(),
        assetResponse.json(),
        sheetsResponse.json(),
      ]);
      const sheets = sheetData as CharacterSheetRecord[];
      const sheetByAsset = new Map(sheets.map((sheet) => [sheet.asset_id, sheet]));
      const items: HistoryItem[] = [
        ...generations.map((item: HistoryItem) => ({
          ...item,
          mode: "generated" as const,
          character_name: sheetByAsset.get(item.asset_id)?.character_name,
        })),
        ...uploads.map((item: HistoryItem) => ({
          ...item,
          mode: "uploaded" as const,
          character_name: sheetByAsset.get(item.asset_id)?.character_name,
        })),
      ];
      const knownAssets = new Set(items.map((item) => item.asset_id));
      for (const sheet of sheets) {
        if (!knownAssets.has(sheet.asset_id)) {
          items.push({ ...sheet, mode: "sheet_linked", character_name: sheet.character_name });
        }
      }
      setHistory(items.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at)));
      setAssets(assetData.filter((asset: Asset) => asset.content_type.startsWith("image/")));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load project images.");
    }
  }, [projectId]);

  const loadCharacterOptions = useCallback(async () => {
    if (!projectId) {
      setCharacterOptions([]);
      setCharacterKey("");
      return;
    }
    try {
      const briefResponse = await fetch(`${API_BASE}/api/v1/projects/${projectId}/creative-briefs`);
      if (!briefResponse.ok) throw new Error(await readError(briefResponse));
      const briefs: Array<{ id: string; title: string }> = await briefResponse.json();
      const directionLists = await Promise.all(
        briefs.map(async (brief) => {
          const response = await fetch(
            `${API_BASE}/api/v1/creative-briefs/${brief.id}/art-directions?limit=1`,
          );
          if (!response.ok) throw new Error(await readError(response));
          return (await response.json()) as Array<{
            id: string;
            title: string;
            content: {
              characters: Omit<
                CharacterOption,
                "key" | "art_direction_id" | "art_direction_title"
              >[];
            };
          }>;
        }),
      );
      const options = directionLists.flatMap((directions) =>
        directions.flatMap((direction) =>
          direction.content.characters.map((character) => ({
            ...character,
            key: `${direction.id}:${character.name}`,
            art_direction_id: direction.id,
            art_direction_title: direction.title,
          })),
        ),
      );
      setCharacterOptions(options);
      setCharacterKey((current) => (options.some((item) => item.key === current) ? current : ""));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not load Art Direction characters.");
    }
  }, [projectId]);

  useEffect(() => {
    void loadWorkspace();
  }, [loadWorkspace]);

  useEffect(() => {
    void loadHistory();
  }, [loadHistory]);

  useEffect(() => {
    void loadCharacterOptions();
  }, [loadCharacterOptions]);

  const projectLabel = useMemo(
    () => projects.find((project) => project.id === projectId)?.name || "Select a project",
    [projects, projectId],
  );

  function handleProviderChange(event: ChangeEvent<HTMLSelectElement>) {
    const nextProvider = providers.find((item) => item.name === event.target.value);
    setProviderName(event.target.value);
    setModel(nextProvider?.default_model || nextProvider?.models[0] || "");
  }

  async function handleGenerate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectId || !selectedProvider?.configured || !model || !prompt.trim()) return;
    setBusy(true);
    setError("");
    setNotice(
      "The provider is working. Large image requests can take a while; keep this page open.",
    );
    try {
      const response = await fetch(`${API_BASE}/api/v1/projects/${projectId}/image-generations`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          prompt: prompt.trim(),
          provider: providerName,
          model,
          character_sheet: selectedCharacter
            ? {
                art_direction_id: selectedCharacter.art_direction_id,
                character_name: selectedCharacter.name,
              }
            : undefined,
        }),
      });
      if (!response.ok) throw new Error(await readError(response));
      setPrompt("");
      setNotice("Image generated and saved to this project.");
      await loadHistory();
    } catch (err) {
      setNotice("");
      setError(err instanceof Error ? err.message : "Image generation failed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleUpload(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!projectId || !file) return;
    setBusy(true);
    setError("");
    setNotice("Uploading image and saving it to this project…");
    const form = new FormData();
    form.append("file", file);
    form.append("source", "manual_web");
    if (uploadProvider.trim()) form.append("provider", uploadProvider.trim());
    if (uploadModel.trim()) form.append("model", uploadModel.trim());
    if (selectedCharacter) {
      form.append("art_direction_id", selectedCharacter.art_direction_id);
      form.append("character_name", selectedCharacter.name);
    }
    if (prompt.trim()) form.append("prompt", prompt.trim());
    if (notes.trim()) form.append("notes", notes.trim());
    try {
      const response = await fetch(`${API_BASE}/api/v1/projects/${projectId}/image-uploads`, {
        method: "POST",
        body: form,
      });
      if (!response.ok) throw new Error(await readError(response));
      setFile(null);
      setPrompt("");
      setNotes("");
      setNotice("Image uploaded and saved to this project.");
      await loadHistory();
    } catch (err) {
      setNotice("");
      setError(err instanceof Error ? err.message : "Image upload failed.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <header className="topbar">
        <a className="brand" href="#top" aria-label="AI Animation Studio home">
          <span className="brand-mark">A</span>
          <span>
            AI ANIMATION <b>STUDIO</b>
          </span>
        </a>
        <div className="topbar-right">
          <a className="audio-back-link" href="/approvals">
            Approvals
          </a>
          <a className="audio-back-link" href="/audio">
            Voice desk
          </a>
          <span className="online-dot" /> LOCAL WORKSPACE <span className="avatar">AS</span>
        </div>
      </header>

      <section className="page-heading" id="top">
        <div>
          <p className="eyebrow">PRODUCTION DEPARTMENT / PHASE 03</p>
          <h1>
            Image <span>desk</span>
          </h1>
          <p className="subheading">
            Create visual assets with your connected providers, or bring in an image you made
            elsewhere.
          </p>
        </div>
        <div className="project-picker">
          <label htmlFor="project">ACTIVE PROJECT</label>
          <select
            id="project"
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
          <span className="project-id">{projectId || "Create a project in API docs first"}</span>
        </div>
      </section>

      {(error || notice) && (
        <div className={`message ${error ? "message-error" : "message-success"}`} role="status">
          {error || notice}
        </div>
      )}

      <ImageWorkspace
        mode={mode}
        setMode={setMode}
        handleGenerate={handleGenerate}
        handleUpload={handleUpload}
        handleProviderChange={handleProviderChange}
        providerName={providerName}
        loading={loading}
        providers={providers}
        selectedProvider={selectedProvider}
        model={model}
        setModel={setModel}
        prompt={prompt}
        setPrompt={setPrompt}
        busy={busy}
        projectId={projectId}
        file={file}
        setFile={setFile}
        uploadProvider={uploadProvider}
        setUploadProvider={setUploadProvider}
        uploadModel={uploadModel}
        setUploadModel={setUploadModel}
        notes={notes}
        setNotes={setNotes}
        activeImage={activeImage}
        activeAsset={activeAsset}
        imageUrl={imageUrl}
        projectLabel={projectLabel}
        characterOptions={characterOptions}
        characterKey={characterKey}
        setCharacterKey={setCharacterKey}
      />
      <ImageLibrary
        assets={assets}
        history={history}
        loading={loading}
        loadHistory={loadHistory}
        imageUrl={imageUrl}
      />
      <footer className="footer">
        <span>AI ANIMATION STUDIO</span>
        <span>VISUAL DEVELOPMENT WORKSPACE</span>
        <span>API: {API_BASE}</span>
      </footer>
    </main>
  );
}
