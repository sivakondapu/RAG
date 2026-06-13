export interface FileIngestionResult {
  document_id: string;
  file_name: string;
  status: string;
  parsed_documents: number;
  chunked_documents: number;
  message: string;
}

export interface UploadResponse {
  status: string;
  files: FileIngestionResult[];
  total_chunks_added: number;
}

export interface VectorStatsResponse {
  collection_name: string;
  total_chunks: number;
}

export interface DocumentFileSummary {
  document_id: string;
  file_name: string;
  content_type: string | null;
  size_bytes: number;
  status: string;
  is_synthetic: boolean;
  parsed_documents: number;
  chunked_documents: number;
  allowed_groups: string;
  created_at: string;
  indexed_at: string | null;
}

export interface DocumentListResponse {
  documents: DocumentFileSummary[];
}

export interface DocumentDeleteResponse {
  document_id: string;
  file_name: string;
  deleted_chunks: number;
  status: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export interface SourceReference {
  source: string;
  score: number;
  page: number | null;
  preview: string;
}

export interface ChatQueryResponse {
  answer: string;
  sources: SourceReference[];
  retrieved_chunks: number;
  llm_mode: string;
}

export interface CollectionStats {
  id: string;
  collection_name: string;
  name: string;
  desc: string;
  color: string;
  emoji: string;
  chunks: number;
  docs: number;
}

export interface CollectionsResponse {
  collections: CollectionStats[];
}
