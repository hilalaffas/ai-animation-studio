export type Project = { id: string; name: string; status: string };

export type Provider = {
  name: string;
  configured: boolean;
  is_default: boolean;
  default_model: string | null;
  models: string[];
};

export type Asset = {
  id: string;
  project_id: string;
  file_name: string;
  content_type: string;
  created_at: string;
};

export type HistoryItem = {
  id: string;
  asset_id: string;
  provider: string | null;
  model: string | null;
  prompt: string | null;
  created_at: string;
  mode: "generated" | "uploaded" | "sheet_linked";
  character_name?: string;
};

export type CharacterOption = {
  key: string;
  art_direction_id: string;
  art_direction_title: string;
  name: string;
  role: string;
  silhouette: string;
  distinguishing_features: string[];
  costume_and_materials: string;
  expression_language: string;
};

export type CharacterSheetRecord = {
  id: string;
  asset_id: string;
  art_direction_id: string;
  character_name: string;
  source: string;
  provider: string | null;
  model: string | null;
  prompt: string | null;
  created_at: string;
};
