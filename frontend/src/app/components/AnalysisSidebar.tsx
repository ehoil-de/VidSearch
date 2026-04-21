import { useState } from "react";
import type { Video, AnalysisStatus } from "../types";
import { Progress } from "./ui/progress";
import { Loader2, CheckCircle, XCircle, FileVideo, X } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";

interface AnalysisSidebarProps {
  videos: Video[];
  onVideoClick: (video: Video) => void;
}

const statusLabels: Record<AnalysisStatus, string> = {
  uploading: '업로드 중',
  extracting: '오디오 추출 중',
  transcribing: 'Whisper 전사 중',
  completed: '분석 완료',
  error: '분석 실패',
};

export function AnalysisSidebar({ videos, onVideoClick }: AnalysisSidebarProps) {
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());

  const processingVideos = videos.filter(v =>
    ['uploading', 'extracting', 'transcribing'].includes(v.status)
  );
  const recentCompleted = videos
    .filter(v => v.status === 'completed' && !dismissed.has(v.id))
    .slice(0, 3);

  return (
    <div className="fixed right-0 top-0 h-screen xl:w-96 lg:w-80 md:w-72 hidden md:flex flex-col bg-card border-l border-border z-30">
      <div className="h-[61px] flex-shrink-0" />
      {processingVideos.length > 0 && (
        <div className="px-6 py-3 border-b border-border">
          <p className="text-sm text-muted-foreground">{processingVideos.length}개 분석 중...</p>
        </div>
      )}
      <div className="flex-1 overflow-y-auto p-4 space-y-3">
        <AnimatePresence mode="popLayout">
          {processingVideos.map((video) => (
            <motion.div
              key={video.id}
              initial={{ opacity: 0, x: 20 }}
              animate={{ opacity: 1, x: 0 }}
              exit={{ opacity: 0, x: -20 }}
              className="bg-muted border border-border rounded-lg p-4"
            >
              <div className="flex items-start gap-3 mb-3">
                <div className="w-12 h-12 bg-background rounded flex items-center justify-center flex-shrink-0">
                  <FileVideo className="w-6 h-6 text-primary" />
                </div>
                <div className="flex-1 min-w-0">
                  <h3 className="text-sm truncate mb-1">{video.filename}</h3>
                  <div className="flex items-center gap-2 text-xs text-muted-foreground">
                    <Loader2 className="w-3 h-3 animate-spin text-primary" />
                    <span>{statusLabels[video.status]}</span>
                  </div>
                </div>
              </div>
              <div className="space-y-2">
                <div className="flex justify-between text-xs">
                  <span className="text-muted-foreground">진행률</span>
                  <span className="text-primary">{video.progress}%</span>
                </div>
                <Progress value={video.progress} className="h-1" />
              </div>
            </motion.div>
          ))}
        </AnimatePresence>

        {processingVideos.length === 0 && recentCompleted.length > 0 && (
          <div className="space-y-3">
            <h3 className="text-sm text-muted-foreground px-2">최근 완료</h3>
            {recentCompleted.map((video) => (
              <motion.div
                key={video.id}
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                className="bg-muted border border-border rounded-lg p-4 cursor-pointer hover:border-primary/50 transition-colors"
                onClick={() => onVideoClick(video)}
              >
                <div className="flex items-start gap-3">
                  <div className="w-12 h-12 bg-background rounded flex items-center justify-center flex-shrink-0">
                    <CheckCircle className="w-6 h-6 text-green-500" />
                  </div>
                  <div className="flex-1 min-w-0">
                    <h3 className="text-sm truncate mb-1">{video.filename}</h3>
                    <p className="text-xs text-muted-foreground">분석 완료</p>
                  </div>
                  <button
                    onClick={(e) => { e.stopPropagation(); setDismissed(prev => new Set(prev).add(video.id)); }}
                    className="flex-shrink-0 w-6 h-6 flex items-center justify-center rounded hover:bg-muted-foreground/20 transition-colors text-muted-foreground hover:text-foreground"
                  >
                    <X className="w-3.5 h-3.5" />
                  </button>
                </div>
              </motion.div>
            ))}
          </div>
        )}

        {processingVideos.length === 0 && recentCompleted.length === 0 && videos.filter(v => v.status === 'error' && !dismissed.has(v.id)).length === 0 && (
          <div className="text-center pt-40 pb-12 text-muted-foreground">
            <FileVideo className="w-12 h-12 mx-auto mb-3 opacity-20" />
            <p className="text-sm">분석 대기 중인 영상이 없습니다</p>
          </div>
        )}

        {/* 에러 목록 */}
        {videos.filter(v => v.status === 'error' && !dismissed.has(v.id)).map((video) => (
          <motion.div
            key={video.id}
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            className="bg-muted border border-red-300 rounded-lg p-4"
          >
            <div className="flex items-start gap-3">
              <div className="w-12 h-12 bg-background rounded flex items-center justify-center flex-shrink-0">
                <XCircle className="w-6 h-6 text-red-500" />
              </div>
              <div className="flex-1 min-w-0">
                <h3 className="text-sm truncate mb-1">{video.filename}</h3>
                <p className="text-xs text-red-500">{video.error ?? '분석 실패'}</p>
              </div>
              <button
                onClick={() => setDismissed(prev => new Set(prev).add(video.id))}
                className="flex-shrink-0 w-6 h-6 flex items-center justify-center rounded hover:bg-red-100 transition-colors text-red-400 hover:text-red-600"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </motion.div>
        ))}
      </div>
    </div>
  );
}
