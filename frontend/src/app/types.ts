export type AnalysisStatus =
  | 'uploading'
  | 'extracting'
  | 'transcribing'
  | 'completed'
  | 'done'
  | 'error';

export type ReviewStatus = 'auto' | 'edited' | 'approved';

export interface Segment {
  id: number;
  start: number; // seconds
  end: number;   // seconds
  text: string;
  review_status?: ReviewStatus; // auto: 모델 결과 그대로, edited: 사람이 수정, approved: 사람이 확인
  reviewed_at?: string | null;
}

export interface ReviewSummary {
  total: number;
  auto: number;
  edited: number;
  approved: number;
}

export type ReviewErrorCategory = "spacing" | "punctuation" | "number" | "latin" | "other";

// 사람이 확인한 구간에서 모델 원문과 확정 텍스트를 비교한 결과
export interface ReviewMetrics {
  reviewed: number;
  changed: number;
  segment_error_rate: number | null;
  cer: number | null;
  normalized_cer: number | null;
  categories: Record<ReviewErrorCategory, number>;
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
  review?: ReviewSummary;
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
  video?: {
    filename: string;
    thumbnail_url?: string | null;
    source_cloud?: string | null;
    source_path?: string | null;
    folder_id?: string | null;
  };
}

export interface ClipDraft {
  id: string;
  videoId: string;
  videoFilename: string;
  thumbnailUrl?: string | null;
  startTime: number;
  endTime: number;
  transcriptText: string;
}

export interface ClipRange {
  startTime: number;
  endTime: number;
}

export interface ClipLibraryItem {
  id: string;
  library_id: string;
  video_id: string;
  position: number;
  start_time: number;
  end_time: number;
  transcript_text?: string | null;
  video?: {
    filename: string;
    thumbnail_url?: string | null;
    source_cloud?: string | null;
    source_path?: string | null;
    folder_id?: string | null;
  } | null;
}

export interface ClipLibrary {
  id: string;
  folder_id?: string | null;
  title: string;
  description?: string | null;
  selection_reason?: string | null;
  keywords?: string[];
  generation_source?: string | null;
  created_at?: string | null;
  updated_at?: string | null;
  items: ClipLibraryItem[];
}

export interface Folder {
  id: string;
  name: string;
  parent_id?: string | null;
  sort_order: number;
  created_at?: string | null;
  updated_at?: string | null;
}

export interface CurrentUser {
  id: string;
  email: string;
  name?: string | null;
  picture_url?: string | null;
}
