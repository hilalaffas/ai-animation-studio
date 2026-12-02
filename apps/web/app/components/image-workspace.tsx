import type { ChangeEventHandler, Dispatch, FormEventHandler, SetStateAction } from "react";
import type { Asset, CharacterOption, HistoryItem, Provider } from "@/lib/image-types";

type ImageWorkspaceProps = {
  mode: "generate" | "upload";
  setMode: Dispatch<SetStateAction<"generate" | "upload">>;
  handleGenerate: FormEventHandler<HTMLFormElement>;
  handleUpload: FormEventHandler<HTMLFormElement>;
  handleProviderChange: ChangeEventHandler<HTMLSelectElement>;
  providerName: string;
  loading: boolean;
  providers: Provider[];
  selectedProvider?: Provider;
  model: string;
  setModel: Dispatch<SetStateAction<string>>;
  prompt: string;
  setPrompt: Dispatch<SetStateAction<string>>;
  busy: boolean;
  projectId: string;
  file: File | null;
  setFile: Dispatch<SetStateAction<File | null>>;
  uploadProvider: string;
  setUploadProvider: Dispatch<SetStateAction<string>>;
  uploadModel: string;
  setUploadModel: Dispatch<SetStateAction<string>>;
  notes: string;
  setNotes: Dispatch<SetStateAction<string>>;
  activeImage?: HistoryItem;
  activeAsset?: Asset;
  imageUrl: (assetId: string) => string;
  projectLabel: string;
  characterOptions: CharacterOption[];
  characterKey: string;
  setCharacterKey: Dispatch<SetStateAction<string>>;
};

export function ImageWorkspace(props: ImageWorkspaceProps) {
  const {
    mode,
    setMode,
    handleGenerate,
    handleUpload,
    handleProviderChange,
    providerName,
    loading,
    providers,
    selectedProvider,
    model,
    setModel,
    prompt,
    setPrompt,
    busy,
    projectId,
    file,
    setFile,
    uploadProvider,
    setUploadProvider,
    uploadModel,
    setUploadModel,
    notes,
    setNotes,
    activeImage,
    activeAsset,
    imageUrl,
    projectLabel,
    characterOptions,
    characterKey,
    setCharacterKey,
  } = props;

  return (
    <section className="work-grid">
      <div className="panel composer">
        <div className="panel-heading">
          <div>
            <p className="eyebrow">IMAGE WORKFLOW</p>
            <h2>Bring your vision in</h2>
          </div>
          <span className="step-count">
            01 <i>/ 02</i>
          </span>
        </div>
        <div className="mode-switch" role="tablist" aria-label="Choose image workflow">
          <button
            className={mode === "generate" ? "mode-active" : ""}
            onClick={() => setMode("generate")}
            role="tab"
            aria-selected={mode === "generate"}
          >
            <span className="mode-icon">✳</span>
            <span>
              <b>Generate with AI</b>
              <small>Use a connected provider</small>
            </span>
          </button>
          <button
            className={mode === "upload" ? "mode-active" : ""}
            onClick={() => setMode("upload")}
            role="tab"
            aria-selected={mode === "upload"}
          >
            <span className="mode-icon upload-icon">↑</span>
            <span>
              <b>Upload an image</b>
              <small>From Gemini Web or elsewhere</small>
            </span>
          </button>
        </div>

        {mode === "generate" ? (
          <form className="form-body" onSubmit={handleGenerate}>
            <CharacterSheetPicker
              options={characterOptions}
              value={characterKey}
              onChange={setCharacterKey}
            />
            <div className="field-row">
              <label className="field">
                PROVIDER
                <select
                  value={providerName}
                  onChange={handleProviderChange}
                  disabled={loading || providers.length === 0}
                >
                  {providers.map((provider) => (
                    <option key={provider.name} value={provider.name}>
                      {provider.name}
                      {provider.is_default ? " · default" : ""}
                    </option>
                  ))}
                </select>
              </label>
              <label className="field">
                MODEL
                <select
                  value={model}
                  onChange={(event) => setModel(event.target.value)}
                  disabled={!selectedProvider?.models.length}
                >
                  {selectedProvider?.models.map((value) => (
                    <option key={value} value={value}>
                      {value}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {selectedProvider && (
              <p
                className={`provider-state ${selectedProvider.configured ? "is-ready" : "is-missing"}`}
              >
                <span />
                {selectedProvider.configured
                  ? "Provider configured"
                  : "Provider needs configuration"}
              </p>
            )}
            <label className="field prompt-field">
              IMAGE PROMPT
              <textarea
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                maxLength={2048}
                rows={6}
                placeholder="Describe the image you want to create…"
                required
              />
              <span className="field-hint">
                Describe character, setting, lighting and composition. {prompt.length}/2048
              </span>
            </label>
            {selectedProvider && !selectedProvider.configured && (
              <div className="inline-note">
                Configure this provider in the API environment before generating. You can still
                upload an image from the other tab.
              </div>
            )}
            <button
              className="primary-button"
              type="submit"
              disabled={
                busy ||
                loading ||
                !projectId ||
                !selectedProvider?.configured ||
                !model ||
                !prompt.trim()
              }
            >
              {busy ? (
                <>
                  <span className="spinner" /> Generating image…
                </>
              ) : (
                <>
                  Generate image <span>↗</span>
                </>
              )}
            </button>
            <p className="cost-note">
              Provider usage may consume quota or incur charges. No automatic retries.
            </p>
          </form>
        ) : (
          <form className="form-body" onSubmit={handleUpload}>
            <CharacterSheetPicker
              options={characterOptions}
              value={characterKey}
              onChange={setCharacterKey}
            />
            <label className="dropzone">
              <input
                type="file"
                accept="image/jpeg,image/png,image/webp"
                onChange={(event) => setFile(event.target.files?.[0] || null)}
              />
              <span className="drop-icon">↑</span>
              <b>{file ? file.name : "Choose an image or drop it here"}</b>
              <small>
                {file
                  ? `${(file.size / 1024 / 1024).toFixed(2)} MB`
                  : "JPEG, PNG or WebP · up to 20 MB"}
              </small>
            </label>
            <div className="field-row">
              <label className="field">
                SOURCE / PROVIDER
                <input
                  value={uploadProvider}
                  onChange={(event) => setUploadProvider(event.target.value)}
                  maxLength={80}
                  placeholder="Gemini Web"
                />
              </label>
              <label className="field">
                MODEL <span className="optional">OPTIONAL</span>
                <input
                  value={uploadModel}
                  onChange={(event) => setUploadModel(event.target.value)}
                  maxLength={160}
                  placeholder="Model shown in Gemini"
                />
              </label>
            </div>
            <label className="field prompt-field">
              PROMPT USED <span className="optional">OPTIONAL</span>
              <textarea
                value={prompt}
                onChange={(event) => setPrompt(event.target.value)}
                maxLength={2048}
                rows={3}
                placeholder="Paste the prompt you used in Gemini Web…"
              />
            </label>
            <label className="field prompt-field">
              NOTES <span className="optional">OPTIONAL</span>
              <input
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
                maxLength={2000}
                placeholder="Version, changes, or review notes"
              />
            </label>
            <button
              className="primary-button"
              type="submit"
              disabled={busy || loading || !projectId || !file}
            >
              {busy ? (
                <>
                  <span className="spinner" /> Uploading image…
                </>
              ) : (
                <>
                  Save to project <span>↗</span>
                </>
              )}
            </button>
            <p className="cost-note">
              Manual uploads are stored in project assets and do not call an image provider.
            </p>
          </form>
        )}
      </div>

      <ImagePreview
        activeImage={activeImage}
        activeAsset={activeAsset}
        imageUrl={imageUrl}
        projectLabel={projectLabel}
      />
    </section>
  );
}

function CharacterSheetPicker({
  options,
  value,
  onChange,
}: {
  options: CharacterOption[];
  value: string;
  onChange: Dispatch<SetStateAction<string>>;
}) {
  return (
    <label className="field">
      CHARACTER SHEET <span className="optional">OPTIONAL</span>
      <select value={value} onChange={(event) => onChange(event.target.value)}>
        <option value="">Save as a regular image</option>
        {options.map((character) => (
          <option key={character.key} value={character.key}>
            {character.name} · {character.art_direction_title}
          </option>
        ))}
      </select>
      {options.length === 0 && (
        <span className="field-hint">
          Create an Art Direction first to register character sheets.
        </span>
      )}
    </label>
  );
}

function ImagePreview({
  activeImage,
  activeAsset,
  imageUrl,
  projectLabel,
}: Pick<ImageWorkspaceProps, "activeImage" | "activeAsset" | "imageUrl" | "projectLabel">) {
  return (
    <div className="panel preview-panel">
      <div className="preview-top">
        <div>
          <p className="eyebrow">LATEST PROJECT IMAGE</p>
          <h2>
            {activeImage?.character_name
              ? `Character sheet · ${activeImage.character_name}`
              : activeImage
                ? activeImage.mode === "generated"
                  ? "AI generation"
                  : "Manual upload"
                : "Preview"}
          </h2>
        </div>
        <span className="preview-badge">{activeImage ? "SAVED" : "AWAITING IMAGE"}</span>
      </div>
      <div className="preview-frame">
        {activeImage ? (
          <img
            src={imageUrl(activeImage.asset_id)}
            alt={activeAsset?.file_name || "Latest project image"}
          />
        ) : (
          <div className="empty-preview">
            <span className="empty-spark">✳</span>
            <b>Your next frame starts here</b>
            <p>Generate an image or upload one to see it in this project.</p>
          </div>
        )}
      </div>
      <div className="preview-caption">
        <div>
          <span className="caption-label">PROJECT</span>
          <b>{projectLabel}</b>
        </div>
        <div>
          <span className="caption-label">MODEL / SOURCE</span>
          <b>
            {activeImage
              ? [activeImage.provider, activeImage.model].filter(Boolean).join(" · ") ||
                (activeImage.mode === "uploaded" ? "Manual upload" : "—")
              : "—"}
          </b>
        </div>
      </div>
    </div>
  );
}
