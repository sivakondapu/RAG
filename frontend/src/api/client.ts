import type {
  ChatMessage,
  ChatQueryResponse,
  CollectionsResponse,
  DocumentDeleteResponse,
  DocumentListResponse,
  UploadResponse,
  VectorStatsResponse
} from "../types/api";

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "/api/v1";

/**
 * Get the Clerk auth token from the Clerk session.
 * This is used to authenticate all API requests.
 */
// Clerk sets window.Clerk after <ClerkProvider> mounts — the only way to
// get a token outside a React component in @clerk/clerk-react v5.
type ClerkWindow = Window & {
  Clerk?: {
    session?: {
      getToken: (opts?: { template?: string }) => Promise<string | null>;
    };
  };
};

async function getAuthToken(): Promise<string | null> {
  try {
    const clerk = (window as ClerkWindow).Clerk;
    if (clerk?.session) {
      // "RAG" must match the JWT Template name in the Clerk dashboard.
      // That template embeds the custom `groups` claim used for document-level auth.
      return await clerk.session.getToken({ template: "RAG" });
    }
  } catch (error) {
    console.warn("Failed to get auth token:", error);
  }
  return null;
}

/**
 * Create request headers with auth token if available.
 */
async function getAuthHeaders(): Promise<Record<string, string>> {
  const token = await getAuthToken();
  const headers: Record<string, string> = {};
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return headers;
}

async function parseResponse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    if (response.status === 413) {
      throw new Error(
        "Upload failed: file is too large for the current gateway limit. " +
          "Try a smaller file or increase the configured upload size."
      );
    }
    const detail = await response.text();
    throw new Error(detail || `Request failed with status ${response.status}`);
  }
  return (await response.json()) as T;
}

export async function uploadDocuments(
  files: File[],
  options: { department?: string; allowedGroups?: string } = {}
): Promise<UploadResponse> {
  const form = new FormData();
  files.forEach((file) => form.append("files", file));
  form.append("department", options.department ?? "general");
  form.append("allowed_groups", options.allowedGroups ?? "*");
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/documents/upload`, {
    method: "POST",
    body: form,
    headers
  });
  return parseResponse<UploadResponse>(response);
}

export async function indexSyntheticData(): Promise<UploadResponse> {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/documents/index-synthetic`, {
    method: "POST",
    headers
  });
  return parseResponse<UploadResponse>(response);
}

export async function getVectorStats(): Promise<VectorStatsResponse> {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/documents/stats`, {
    headers
  });
  return parseResponse<VectorStatsResponse>(response);
}

export async function listDocuments(): Promise<DocumentListResponse> {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/documents/files`, {
    headers
  });
  return parseResponse<DocumentListResponse>(response);
}

export async function deleteDocument(documentId: string): Promise<DocumentDeleteResponse> {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/documents/files/${documentId}`, {
    method: "DELETE",
    headers
  });
  return parseResponse<DocumentDeleteResponse>(response);
}

export async function downloadDocument(documentId: string): Promise<void> {
  const headers = await getAuthHeaders();
  const response = await fetch(`${API_BASE_URL}/documents/files/${documentId}/download`, { headers });
  if (!response.ok) throw new Error(`Download failed: ${response.status}`);

  const blob = await response.blob();
  const disposition = response.headers.get("Content-Disposition") ?? "";
  const match = disposition.match(/filename="([^"]+)"/);
  const filename = match?.[1] ?? `document-${documentId}`;

  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export async function getCollections(): Promise<CollectionsResponse> {
  const headers = await getAuthHeaders();
  const response = await fetch(`${API_BASE_URL}/collections`, { headers });
  return parseResponse<CollectionsResponse>(response);
}

export async function queryRag(question: string, chatHistory: ChatMessage[]): Promise<ChatQueryResponse> {
  const headers = await getAuthHeaders();

  const response = await fetch(`${API_BASE_URL}/chat/query`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...headers
    },
    body: JSON.stringify({
      question,
      top_k: 6,
      chat_history: chatHistory
    })
  });
  return parseResponse<ChatQueryResponse>(response);
}
