import { useState, useCallback, useRef, useEffect } from "react";
import { VideoUpload } from "./components/VideoUpload";
import type { UploadOptions } from "./components/UploadModal";
import { AnalysisSidebar } from "./components/AnalysisSidebar";
import { VideoDetailModal } from "./components/VideoDetailModal";
import { VideoLibrary } from "./components/VideoLibrary";
import type { Video, AnalysisStatus, Segment } from "./types";
import { Logo } from "./components/Logo";
import { Input } from "./components/ui/input";
import { Search } from "lucide-react";
import { motion } from "motion/react";

interface DropboxStatus {
  connected: boolean;
  configured?: boolean;
  account_name?: string;
}

const API_BASE = "/api";
const POLL_INTERVAL_MS = 2000;

const STATUS_PROGRESS: Record<string, number> = {
  uploading: 10,
  extracting: 40,
  transcribing: 75,
  completed: 100,
  error: 0,
};

export default function App() {
  // 전체 라이브러리 상태와 검색 결과를 분리해 관리한다.
  const [videos, setVideos] = useState<Video[]>([]);
  const [searchResults, setSearchResults] = useState<Video[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [selectedVideo, setSelectedVideo] = useState<Video | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [dropboxStatus, setDropboxStatus] = useState<DropboxStatus | null>(null);
  const pollingRefs = useRef<Record<string, ReturnType<typeof setInterval>>>({});

  // 초기 진입 시 분석 완료된 영상 목록을 가져온다.
  const loadVideos = useCallback(() => {
    fetch(`${API_BASE}/videos`)
      .then(res => res.json())
      .then((data: Array<{video_id: string; filename: string; file_size: number; status: string; result: Video['result']}>) => {
        const loaded: Video[] = data.map(v => ({
          id: v.video_id,
          filename: v.filename,
          fileSize: v.file_size,
          status: 'done',
          progress: 100,
          result: v.result,
        }));
        setVideos(loaded);
      })
      .catch(() => {});
  }, []);

  useEffect(() => {
    loadVideos();
  }, [loadVideos]);

  // Dropbox 버튼 상태와 계정명을 그리기 위한 상태 조회다.
  const fetchDropboxStatus = useCallback(() => {
    fetch(`${API_BASE}/auth/dropbox/status`)
      .then(res => res.json())
      .then((data: DropboxStatus) => setDropboxStatus(data))
      .catch(() => {});
  }, []);

  useEffect(() => {
    fetchDropboxStatus();

    // OAuth callback 이후 붙는 쿼리스트링을 지우고 상태를 다시 동기화한다.
    const params = new URLSearchParams(window.location.search);
    if (params.has("dropbox")) {
      window.history.replaceState({}, "", window.location.pathname);
      fetchDropboxStatus();
    }
  }, [fetchDropboxStatus]);

  useEffect(() => {
    const query = searchQuery.trim();
    if (!query) {
      setSearchResults(null);
      setSearchError(null);
      return;
    }

    // 타이핑 중 매 요청을 막기 위해 짧은 debounce를 둔다.
    const timer = setTimeout(() => {
      fetch(`${API_BASE}/search?q=${encodeURIComponent(query)}`)
        .then(async (res) => {
          if (!res.ok) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.detail ?? `HTTP ${res.status}`);
          }
          return res.json();
        })
        .then((data: Array<{
          video_id: string;
          filename: string;
          file_size: number;
          status: string;
          result: Video["result"];
          match_types?: string[];
          matched_keywords?: string[];
          matched_segments?: Segment[];
        }>) => {
          const loaded: Video[] = data.map(v => ({
            id: v.video_id,
            filename: v.filename,
            fileSize: v.file_size,
            status: 'done',
            progress: 100,
            result: v.result,
            search: {
              matchTypes: v.match_types ?? [],
              matchedKeywords: v.matched_keywords ?? [],
              matchedSegments: v.matched_segments ?? [],
            },
          }));
          setSearchError(null);
          setSearchResults(loaded);
        })
        .catch((e: unknown) => {
          setSearchResults([]);
          setSearchError(e instanceof Error ? e.message : "검색 중 오류가 발생했습니다.");
        });
    }, 250);

    return () => clearTimeout(timer);
  }, [searchQuery]);

  const updateVideo = useCallback((id: string, patch: Partial<Video>) => {
    setVideos(prev => prev.map(v => v.id === id ? { ...v, ...patch } : v));
  }, []);

  // 업로드/분석 중인 항목은 별도 폴링으로 상태를 갱신한다.
  const startPolling = useCallback((videoId: string) => {
    if (pollingRefs.current[videoId]) return;

    const timer = setInterval(async () => {
      try {
        const res = await fetch(`${API_BASE}/videos/${videoId}/status`);
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const data = await res.json();

        const status = data.status as AnalysisStatus;
        const progress = STATUS_PROGRESS[status] ?? 0;

        if (status === 'completed') {
          updateVideo(videoId, { status, progress, result: data.result });
          // 검색 중이 아닐 때만 기본 라이브러리 목록을 새로 동기화한다.
          if (!searchQuery.trim()) {
            loadVideos();
          }
          clearInterval(pollingRefs.current[videoId]);
          delete pollingRefs.current[videoId];
        } else if (status === 'error') {
          updateVideo(videoId, { status, progress: 0, error: data.error ?? '분석 중 오류 발생' });
          clearInterval(pollingRefs.current[videoId]);
          delete pollingRefs.current[videoId];
        } else {
          updateVideo(videoId, { status, progress });
        }
      } catch {
        // 일시적인 네트워크 오류는 무시하고 계속 폴링
      }
    }, POLL_INTERVAL_MS);

    pollingRefs.current[videoId] = timer;
  }, [loadVideos, searchQuery, updateVideo]);

  // 로컬 파일 업로드는 즉시 임시 카드로 추가한 뒤 서버 응답으로 실제 id를 치환한다.
  const handleVideoUpload = useCallback(async (file: File, options: UploadOptions) => {
    const tempId = `temp-${Date.now()}`;
    const newVideo: Video = {
      id: tempId,
      filename: file.name,
      fileSize: file.size,
      status: 'uploading',
      progress: STATUS_PROGRESS.uploading,
    };
    setVideos(prev => [newVideo, ...prev]);

    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("transcribe", String(options.transcribe));
      if (options.transcribe) {
        formData.append("audio_format", options.audioFormat);
        formData.append("language", options.language);
        formData.append("analysis_language", options.analysisLanguage);
        if (options.prompt) formData.append("prompt", options.prompt);
      }
      if (!options.transcribe && options.note) formData.append("note", options.note);

      const res = await fetch(`${API_BASE}/videos/analyze`, {
        method: "POST",
        body: formData,
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail ?? `HTTP ${res.status}`);
      }

      const { video_id } = await res.json();

      setVideos(prev => prev.map(v =>
        v.id === tempId
          ? { ...v, id: video_id, status: 'extracting', progress: STATUS_PROGRESS.extracting }
          : v
      ));

      startPolling(video_id);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : '업로드 실패';
      setVideos(prev => prev.map(v =>
        v.id === tempId ? { ...v, status: 'error', error: msg } : v
      ));
    }
  }, [startPolling]);

  // Dropbox 선택도 로컬 업로드와 같은 UI 상태 머신을 재사용한다.
  const handleDropboxAnalyze = useCallback(async (dropboxPath: string, options: UploadOptions) => {
    const filename = dropboxPath.split("/").pop() ?? dropboxPath;
    const tempId = `temp-${Date.now()}`;
    const newVideo: Video = {
      id: tempId,
      filename,
      fileSize: 0,
      status: 'uploading',
      progress: STATUS_PROGRESS.uploading,
    };
    setVideos(prev => [newVideo, ...prev]);

    try {
      const formData = new FormData();
      formData.append("dropbox_path", dropboxPath);
      formData.append("transcribe", String(options.transcribe));
      if (options.transcribe) {
        formData.append("audio_format", options.audioFormat);
        formData.append("language", options.language);
        formData.append("analysis_language", options.analysisLanguage);
        if (options.prompt) formData.append("prompt", options.prompt);
      }
      if (!options.transcribe && options.note) formData.append("note", options.note);

      const res = await fetch(`${API_BASE}/dropbox/analyze`, {
        method: "POST",
        body: formData,
      });

      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail ?? `HTTP ${res.status}`);
      }

      const { video_id } = await res.json();

      setVideos(prev => prev.map(v =>
        v.id === tempId
          ? { ...v, id: video_id, status: 'extracting', progress: STATUS_PROGRESS.extracting }
          : v
      ));

      startPolling(video_id);
    } catch (e: unknown) {
      const msg = e instanceof Error ? e.message : '분석 시작 실패';
      setVideos(prev => prev.map(v =>
        v.id === tempId ? { ...v, status: 'error', error: msg } : v
      ));
    }
  }, [startPolling]);

  const handleVideoDone = useCallback((id: string) => {
    setVideos(prev => prev.map(v => v.id === id ? { ...v, status: 'done' } : v));
  }, []);

  const handleVideoDelete = useCallback(async (video: Video, e: React.MouseEvent) => {
    e.stopPropagation();
    await fetch(`${API_BASE}/videos/${video.id}`, { method: 'DELETE' });
    setVideos(prev => prev.filter(v => v.id !== video.id));
    setSearchResults(prev => prev?.filter(v => v.id !== video.id) ?? null);
  }, []);

  const handleVideoClick = useCallback((video: Video) => {
    if (video.status === 'completed' || video.status === 'done') {
      setSelectedVideo(video);
      setIsDetailOpen(true);
    }
  }, []);

  const isUploading = videos.some(v =>
    ['uploading', 'extracting', 'transcribing'].includes(v.status)
  );
  // 검색어가 있으면 검색 결과를, 없으면 전체 라이브러리를 메인 뷰에 사용한다.
  const libraryVideos = searchQuery.trim() ? (searchResults ?? []) : videos;

  return (
    <div className="min-h-screen bg-background text-foreground">
      <motion.header
        initial={{ opacity: 0, y: -20 }}
        animate={{ opacity: 1, y: 0 }}
        className="border-b border-border bg-card/80 backdrop-blur-xl sticky top-0 z-40"
      >
        <div className="px-8 py-2.5">
          <div className="flex items-center gap-4">
            <Logo />
            <div className="flex-1 flex justify-center">
              <div className="relative w-full max-w-xl">
                <Search className="absolute left-3 top-1/2 -translate-y-1/2 w-4 h-4 text-muted-foreground" />
                <Input
                  placeholder="전사 내용, 파일명으로 검색..."
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  className="pl-9 bg-muted border-border focus:border-primary/50 h-10 text-sm"
                />
              </div>
            </div>
            <VideoUpload
              onVideoUpload={handleVideoUpload}
              onDropboxAnalyze={handleDropboxAnalyze}
              dropboxStatus={dropboxStatus}
              disabled={isUploading}
            />
          </div>
        </div>
      </motion.header>

      <div className="flex">
        <main className="flex-1 px-8 py-4 xl:mr-96 lg:mr-80 md:mr-72 mr-0">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.2 }}
          >
            <VideoLibrary videos={libraryVideos} onVideoClick={handleVideoClick} onVideoDelete={handleVideoDelete} searchQuery={searchQuery} />
            {searchError && (
              <p className="mt-4 text-sm text-red-500">{searchError}</p>
            )}
          </motion.div>
        </main>

        <AnalysisSidebar videos={videos} onVideoClick={handleVideoClick} onVideoDone={handleVideoDone} />
      </div>

      <VideoDetailModal
        video={selectedVideo}
        open={isDetailOpen}
        onClose={() => {
          setIsDetailOpen(false);
          setSelectedVideo(null);
        }}
      />
    </div>
  );
}
