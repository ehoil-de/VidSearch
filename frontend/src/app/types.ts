export type AnalysisStatus =
  | 'uploading'
  | 'extracting'
  | 'transcribing'
  | 'completed'
  | 'done'
  | 'error';

export interface Segment {
  id: number;
  start: number; // seconds
  end: number;   // seconds
  text: string;
}

export interface SearchMatch {
  matchTypes?: string[];
  matchedKeywords?: string[];
  matchedSegments?: Segment[];
}

export interface VideoMetadata {
  duration?: number;
  codec?: string;
  width?: number;
  height?: number;
  has_audio?: boolean;
  source_path?: string;
  source_cloud?: string;
}

export interface VideoResult {
  text: string;
  segments: Segment[];
  thumbnail_url?: string;
  summary?: string | null;
  keywords?: string[];
  mvk?: string[];
  metadata: VideoMetadata;
}

export interface Video {
  id: string;          // server-side job ID
  folderId?: string | null;
  filename: string;
  fileSize: number;
  status: AnalysisStatus;
  progress: number;
  error?: string;
  result?: VideoResult;
  search?: SearchMatch;
}

export interface Clip {
  id: string;
  video_id: string;
  folder_id?: string | null;
  start_time: number;
  end_time: number;
  transcript_text?: string | null;
  title?: string | null;
  description?: string | null;
  keywords?: string[];
  generation_source?: string | null;
  generated_at?: string | null;
  created_at?: string | null;
}

export interface Folder {
  id: string;
  name: string;
  parent_id?: string | null;
  sort_order: number;
  created_at?: string | null;
  updated_at?: string | null;
}
