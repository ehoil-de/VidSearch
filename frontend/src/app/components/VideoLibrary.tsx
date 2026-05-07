import { useState, useRef } from "react";
import type { Video } from "../types";
import { Play, Search, Trash2, FileText } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";

interface VideoLibraryProps {
  videos: Video[];
  onVideoClick: (video: Video) => void;
  onVideoDelete: (video: Video, e: React.MouseEvent) => void;
  searchQuery: string;
}

function formatTime(seconds: number): string {
  const h = Math.floor(seconds / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  const s = Math.floor(seconds % 60);
  if (h > 0) return `${h}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`;
}

function formatFileSize(bytes: number): string {
  if (bytes === 0) return '0 B';
  const k = 1024;
  const sizes = ['B', 'KB', 'MB', 'GB'];
  const i = Math.floor(Math.log(bytes) / Math.log(k));
  return Math.round(bytes / Math.pow(k, i) * 100) / 100 + ' ' + sizes[i];
}

export function VideoLibrary({ videos, onVideoClick, onVideoDelete, searchQuery }: VideoLibraryProps) {
  const [deleteTarget, setDeleteTarget] = useState<Video | null>(null);
  const [summaryPopoverId, setSummaryPopoverId] = useState<string | null>(null);
  const hoverTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const completedVideos = videos.filter(v => v.status === 'completed' || v.status === 'done');

  const filteredVideos = completedVideos.filter(video => {
    if (!searchQuery) return true;
    const query = searchQuery.toLowerCase();
    return (
      video.filename.toLowerCase().includes(query) ||
      video.result?.text.toLowerCase().includes(query) ||
      video.result?.segments.some(s => s.text.toLowerCase().includes(query))
    );
  });

  const getMatchedSegment = (video: Video) => {
    if (!searchQuery || !video.result) return null;
    const query = searchQuery.toLowerCase();
    return video.result.segments.find(s => s.text.toLowerCase().includes(query)) ?? null;
  };

  const handleSummaryMouseEnter = (id: string) => {
    if (hoverTimeoutRef.current) clearTimeout(hoverTimeoutRef.current);
    setSummaryPopoverId(id);
  };

  const handleSummaryMouseLeave = () => {
    hoverTimeoutRef.current = setTimeout(() => setSummaryPopoverId(null), 150);
  };

  const handleSummaryClick = (e: React.MouseEvent, id: string) => {
    e.stopPropagation();
    setSummaryPopoverId(prev => prev === id ? null : id);
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-3xl tracking-wide mb-1">영상 라이브러리</h2>
          <p className="text-sm text-muted-foreground">
            {completedVideos.length}개의 분석 완료된 영상
          </p>
          <div className="mt-3 h-0.5 bg-gradient-to-r from-primary/70 via-primary/40 to-transparent rounded-full w-[calc(100%+12rem)]" />
        </div>
      </div>

      {filteredVideos.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filteredVideos.map((video, index) => {
            const matched = getMatchedSegment(video);
            const hasSummary = !!video.result?.summary;
            const mvk = video.result?.mvk ?? [];
            const isPopoverOpen = summaryPopoverId === video.id;

            return (
              <motion.div
                key={video.id}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ delay: index * 0.05 }}
                onClick={() => onVideoClick(video)}
                className="group cursor-pointer bg-card rounded-lg border border-border hover:border-primary/50 hover:shadow-md transition-all duration-300"
              >
                {/* 썸네일 */}
                <div className="relative bg-muted aspect-video overflow-hidden rounded-t-lg">
                  {video.result?.thumbnail_url ? (
                    <img
                      src={video.result.thumbnail_url}
                      alt={video.filename}
                      className="w-full h-full object-cover"
                    />
                  ) : (
                    <div className="w-full h-full flex items-center justify-center">
                      <Play className="w-16 h-16 text-foreground/10 group-hover:text-primary/30 transition-colors" />
                    </div>
                  )}
                  <div className="absolute inset-0 bg-gradient-to-t from-black/40 to-transparent opacity-100 transition-opacity" />
                  <div className="absolute bottom-2 right-2 bg-black/60 backdrop-blur-sm text-white text-xs px-2 py-1 rounded">
                    {formatFileSize(video.fileSize)}
                  </div>
                  {video.result?.metadata?.duration !== undefined && (
                    <div className="absolute bottom-2 left-2 bg-black/60 backdrop-blur-sm text-white text-xs px-2 py-1 rounded">
                      {formatTime(video.result.metadata.duration)}
                    </div>
                  )}
                </div>

                <div className="p-4">
                  {/* 파일명 + 우측 아이콘 컬럼 */}
                  <div className="flex items-start gap-1.5 mb-2">
                    <h3 className="truncate group-hover:text-primary transition-colors flex-1 text-lg font-medium">
                      {video.filename}
                    </h3>

                    {/* 삭제 + 문서 아이콘 세로 스택 */}
                    <div className="flex flex-col items-center gap-0.5 flex-shrink-0">
                      {/* 삭제 버튼 */}
                      <button
                        onClick={(e) => { e.stopPropagation(); setDeleteTarget(video); }}
                        className="w-6 h-6 flex items-center justify-center rounded hover:bg-red-100 transition-colors text-muted-foreground hover:text-red-500 opacity-100"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>

                      {/* 요약 미리보기 아이콘 */}
                      {hasSummary && (
                        <div className="relative">
                          <button
                            onClick={(e) => handleSummaryClick(e, video.id)}
                            onMouseEnter={() => handleSummaryMouseEnter(video.id)}
                            onMouseLeave={handleSummaryMouseLeave}
                            className="w-6 h-6 flex items-center justify-center rounded hover:bg-primary/10 transition-colors text-muted-foreground hover:text-primary opacity-100"
                          >
                            <FileText className="w-3.5 h-3.5" />
                          </button>

                          <AnimatePresence>
                            {isPopoverOpen && (
                              <motion.div
                                initial={{ opacity: 0, x: -4, scale: 0.97 }}
                                animate={{ opacity: 1, x: 0, scale: 1 }}
                                exit={{ opacity: 0, x: -4, scale: 0.97 }}
                                transition={{ duration: 0.15 }}
                                onMouseEnter={() => handleSummaryMouseEnter(video.id)}
                                onMouseLeave={handleSummaryMouseLeave}
                                onClick={(e) => e.stopPropagation()}
                                className="absolute left-full ml-2 bottom-0 w-64 z-50 bg-card border border-border rounded-lg shadow-xl p-3"
                              >
                                <p className="text-xs font-medium text-primary mb-1.5">AI 요약</p>
                                <p className="text-xs text-muted-foreground leading-relaxed">
                                  {video.result!.summary}
                                </p>
                              </motion.div>
                            )}
                          </AnimatePresence>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* 검색 매칭 세그먼트 or MVK 키워드 */}
                  {matched ? (
                    <div className="bg-primary/10 border border-primary/20 rounded px-3 py-2">
                      <p className="text-xs text-primary mb-1">{formatTime(matched.start)}</p>
                      <p className="text-xs text-muted-foreground line-clamp-2 leading-relaxed">
                        {matched.text.trim()}
                      </p>
                    </div>
                  ) : mvk.length > 0 ? (
                    <div className="flex flex-wrap gap-1.5">
                      {mvk.map((kw, i) => (
                        <span key={i} className="text-xs bg-primary/10 text-primary rounded-full px-2 py-0.5">
                          {kw}
                        </span>
                      ))}
                    </div>
                  ) : null}
                </div>
              </motion.div>
            );
          })}
        </div>
      ) : completedVideos.length > 0 ? (
        <div className="text-center py-16 text-muted-foreground">
          <Search className="w-16 h-16 mx-auto mb-4 opacity-20" />
          <p>검색 결과가 없습니다</p>
          <p className="text-sm mt-1">다른 키워드로 검색해보세요</p>
        </div>
      ) : (
        <div className="flex flex-col items-center justify-center min-h-[50vh] text-muted-foreground">
          <Play className="w-16 h-16 mb-4 opacity-20" />
          <p>아직 분석 완료된 영상이 없습니다</p>
          <p className="text-sm mt-1">영상을 업로드하면 자동으로 분석이 시작됩니다</p>
        </div>
      )}

      <Dialog open={!!deleteTarget} onOpenChange={(open) => { if (!open) setDeleteTarget(null); }}>
        <DialogContent className="sm:max-w-sm">
          <DialogHeader>
            <DialogTitle className="text-base">영상 삭제</DialogTitle>
          </DialogHeader>
          <p className="text-sm text-muted-foreground">
            <span className="font-medium text-foreground">{deleteTarget?.filename}</span>을(를) 삭제하시겠습니까?<br />
            전사 결과와 썸네일도 함께 삭제됩니다.
          </p>
          <div className="flex justify-end gap-2 pt-2">
            <button
              onClick={() => setDeleteTarget(null)}
              className="px-4 py-2 text-sm rounded-lg border border-border hover:bg-muted transition-colors"
            >
              취소
            </button>
            <button
              onClick={(e) => { if (deleteTarget) { onVideoDelete(deleteTarget, e); setDeleteTarget(null); } }}
              className="px-4 py-2 text-sm rounded-lg bg-red-500 text-white hover:bg-red-600 transition-colors"
            >
              삭제
            </button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
