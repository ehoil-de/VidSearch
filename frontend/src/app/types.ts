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
  filename: string;
  fileSize: number;
  status: AnalysisStatus;
  progress: number;
  error?: string;
  result?: VideoResult;
  search?: SearchMatch;
}
