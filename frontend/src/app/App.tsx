import { useState, useCallback, useRef, useEffect } from "react";
import { VideoUpload } from "./components/VideoUpload";
import type { UploadOptions } from "./components/UploadModal";
import { AnalysisSidebar } from "./components/AnalysisSidebar";
import { VideoDetailModal } from "./components/VideoDetailModal";
import { VideoLibrary } from "./components/VideoLibrary";
import type { Video, AnalysisStatus } from "./types";
import { Logo } from "./components/Logo";
import { Input } from "./components/ui/input";
import { Search } from "lucide-react";
import { motion } from "motion/react";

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
  const [videos, setVideos] = useState<Video[]>([]);
  const [selectedVideo, setSelectedVideo] = useState<Video | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const pollingRefs = useRef<Record<string, ReturnType<typeof setInterval>>>({});

  useEffect(() => {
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

  const updateVideo = useCallback((id: string, patch: Partial<Video>) => {
    setVideos(prev => prev.map(v => v.id === id ? { ...v, ...patch } : v));
  }, []);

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
  }, [updateVideo]);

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

  const handleVideoDone = useCallback((id: string) => {
    setVideos(prev => prev.map(v => v.id === id ? { ...v, status: 'done' } : v));
  }, []);

  const handleVideoDelete = useCallback(async (video: Video, e: React.MouseEvent) => {
    e.stopPropagation();
    await fetch(`${API_BASE}/videos/${video.id}`, { method: 'DELETE' });
    setVideos(prev => prev.filter(v => v.id !== video.id));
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
            <VideoUpload onVideoUpload={handleVideoUpload} disabled={isUploading} />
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
            <VideoLibrary videos={videos} onVideoClick={handleVideoClick} onVideoDelete={handleVideoDelete} searchQuery={searchQuery} />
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
