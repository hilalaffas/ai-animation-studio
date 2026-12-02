import type { Asset, HistoryItem } from "@/lib/image-types";

type ImageLibraryProps = {
  assets: Asset[];
  history: HistoryItem[];
  loading: boolean;
  loadHistory: () => Promise<void>;
  imageUrl: (assetId: string) => string;
};

export function ImageLibrary({
  assets,
  history,
  loading,
  loadHistory,
  imageUrl,
}: ImageLibraryProps) {
  return (
    <section className="library-section">
      <div className="library-heading">
        <div>
          <p className="eyebrow">PROJECT ASSETS</p>
          <h2>
            Image library <span>{assets.length.toString().padStart(2, "0")}</span>
          </h2>
        </div>
        <button className="refresh-button" onClick={() => void loadHistory()} disabled={loading}>
          ↻ <span>Refresh</span>
        </button>
      </div>
      {history.length === 0 ? (
        <div className="empty-library">
          {loading
            ? "Loading project images…"
            : "No image history yet. Your generated and uploaded images will appear here."}
        </div>
      ) : (
        <div className="asset-grid">
          {history.map((item) => {
            const asset = assets.find((candidate) => candidate.id === item.asset_id);
            if (!asset) return null;
            return (
              <article className="asset-card" key={`${item.mode}-${item.id}`}>
                <a
                  className="asset-thumb"
                  href={imageUrl(item.asset_id)}
                  target="_blank"
                  rel="noreferrer"
                >
                  <img src={imageUrl(item.asset_id)} alt={asset.file_name} loading="lazy" />
                </a>
                <div className="asset-info">
                  <div className="asset-title">
                    <b>{asset.file_name}</b>
                    <span
                      className={
                        item.character_name
                          ? "tag-character"
                          : item.mode === "generated"
                            ? "tag-generated"
                            : "tag-uploaded"
                      }
                    >
                      {item.character_name
                        ? `CHARACTER · ${item.character_name}`
                        : item.mode === "generated"
                          ? "GENERATED"
                          : item.mode === "uploaded"
                            ? "UPLOADED"
                            : "CHARACTER SHEET"}
                    </span>
                  </div>
                  <p>
                    {[item.provider, item.model].filter(Boolean).join(" · ") || "Manual upload"}
                  </p>
                  <time>{new Date(item.created_at).toLocaleString()}</time>
                </div>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
