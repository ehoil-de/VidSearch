import { useState, useRef } from "react";
import type { ClipDraft, ClipLibrary, ClipLibraryItem, Folder, Segment, Video } from "../types";
import { ArrowDown, ArrowUp, FileVideo, HardDrive, Pencil, Play, Save, Search, Trash2, FileText, Scissors, X } from "lucide-react";
import { motion, AnimatePresence } from "motion/react";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";

function DropboxIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor">
      <path d="M6 2L0 6l6 4-6 4 6 4 6-4-6-4 6-4L6 2zm12 0l-6 4 6 4-6 4 6 4 6-4-6-4 6-4-6-4zM6 16.5L12 21l6-4.5-6-4-6 4z" />
    </svg>
  );
}

function GoogleDriveIcon({ className }: { className?: string }) {
  return (
    <svg className={className} viewBox="0 0 24 24" fill="currentColor">
      <path d="M8.5 3h7l8.5 14.7-3.5 6.1L12 9.1 3.5 23.8 0 17.7 8.5 3z" />
      <path d="M8.5 3 12 9.1 3.5 23.8H0L8.5 3z" opacity=".72" />
      <path d="M15.5 3 24 17.7h-7L8.5 3h7z" opacity=".86" />
      <path d="M3.5 23.8 7 17.7h17l-3.5 6.1h-17z" opacity=".58" />
    </svg>
  );
}

interface VideoLibraryProps {
  videos: Video[];
  clipLibraries: ClipLibrary[];
  folders: Folder[];
  onVideoClick: (video: Video) => void;
  onVideoDelete: (video: Video, e: React.MouseEvent) => void;
  onVideoMove: (video: Video, folderId: string | null) => void;
  onClipLibraryMove: (library: ClipLibrary, folderId: string | null) => void;
  onClipLibraryDelete: (library: ClipLibrary) => void;
  onClipLibraryUpdated: (library: ClipLibrary) => void;
  onClipDraftAdd: (draft: ClipDraft) => void;
  onClipLibraryItemOpen: (item: ClipLibraryItem) => void;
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

function sourceLabel(source?: string | null): string {
  if (source === "dropbox") return "Dropbox";
  if (source === "google_drive") return "Google Drive";
  return "Local";
}

function sourceIcon(source?: string | null) {
  if (source === "dropbox") return <DropboxIcon className="h-3.5 w-3.5" />;
  if (source === "google_drive") return <GoogleDriveIcon className="h-3.5 w-3.5" />;
  return <HardDrive className="h-3.5 w-3.5" />;
}

export function VideoLibrary({
  videos,
  clipLibraries,
  folders,
  onVideoClick,
  onVideoDelete,
  onVideoMove,
  onClipLibraryMove,
  onClipLibraryDelete,
  onClipLibraryUpdated,
  onClipDraftAdd,
  onClipLibraryItemOpen,
  searchQuery,
}: VideoLibraryProps) {
  const [deleteTarget, setDeleteTarget] = useState<Video | null>(null);
  const [selectedClipLibrary, setSelectedClipLibrary] = useState<ClipLibrary | null>(null);
  const [isEditingClipLibrary, setIsEditingClipLibrary] = useState(false);
  const [clipLibraryDraft, setClipLibraryDraft] = useState({
    title: "",
    description: "",
    selectionReason: "",
    keywords: "",
  });
  const [clipLibraryError, setClipLibraryError] = useState<string | null>(null);
  const [summaryPopoverId, setSummaryPopoverId] = useState<string | null>(null);
  const hoverTimeoutRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const isSearchMode = !!searchQuery.trim();

  const completedVideos = videos.filter(v => v.status === 'completed' || v.status === 'done');
  const hasLibraryItems = completedVideos.length > 0 || clipLibraries.length > 0;

  const addSegmentToDraft = (video: Video, segment: Segment) => {
    onClipDraftAdd({
      id: `${video.id}:${segment.start.toFixed(3)}:${segment.end.toFixed(3)}`,
      videoId: video.id,
      videoFilename: video.filename,
      thumbnailUrl: video.result?.thumbnail_url ?? null,
      startTime: segment.start,
      endTime: segment.end,
      transcriptText: segment.text.trim(),
    });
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

  const openClipLibraryEditor = (library: ClipLibrary) => {
    setClipLibraryDraft({
      title: library.title,
      description: library.description ?? "",
      selectionReason: library.selection_reason ?? "",
      keywords: (library.keywords ?? []).join(", "),
    });
    setClipLibraryError(null);
    setIsEditingClipLibrary(true);
  };

  const updateSelectedClipLibrary = (library: ClipLibrary) => {
    setSelectedClipLibrary(library);
    onClipLibraryUpdated(library);
  };

  const saveClipLibraryEdit = async () => {
    if (!selectedClipLibrary) return;
    setClipLibraryError(null);
    const res = await fetch(`/api/clip-libraries/${selectedClipLibrary.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: clipLibraryDraft.title,
        description: clipLibraryDraft.description,
        selection_reason: clipLibraryDraft.selectionReason,
        keywords: clipLibraryDraft.keywords.split(",").map(keyword => keyword.trim()).filter(Boolean),
      }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      setClipLibraryError(data.detail ?? "클립 라이브러리 수정에 실패했습니다.");
      return;
    }
    const library: ClipLibrary = await res.json();
    updateSelectedClipLibrary(library);
    setIsEditingClipLibrary(false);
  };

  const deleteClipLibraryItem = async (itemId: string) => {
    if (!selectedClipLibrary) return;
    if (selectedClipLibrary.items.length <= 1) {
      setClipLibraryError("클립 라이브러리에는 최소 1개의 클립이 필요합니다.");
      return;
    }
    setClipLibraryError(null);
    const res = await fetch(`/api/clip-libraries/${selectedClipLibrary.id}/items/${itemId}`, { method: "DELETE" });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      setClipLibraryError(data.detail ?? "클립 삭제에 실패했습니다.");
      return;
    }
    updateSelectedClipLibrary(await res.json());
  };

  const moveClipLibraryItem = async (itemId: string, direction: -1 | 1) => {
    if (!selectedClipLibrary) return;
    const currentIndex = selectedClipLibrary.items.findIndex(item => item.id === itemId);
    const nextIndex = currentIndex + direction;
    if (currentIndex < 0 || nextIndex < 0 || nextIndex >= selectedClipLibrary.items.length) return;

    const itemIds = selectedClipLibrary.items.map(item => item.id);
    [itemIds[currentIndex], itemIds[nextIndex]] = [itemIds[nextIndex], itemIds[currentIndex]];
    setClipLibraryError(null);
    const res = await fetch(`/api/clip-libraries/${selectedClipLibrary.id}/items/order`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ item_ids: itemIds }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      setClipLibraryError(data.detail ?? "클립 순서 변경에 실패했습니다.");
      return;
    }
    updateSelectedClipLibrary(await res.json());
  };

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-3xl tracking-wide mb-1">영상 라이브러리</h2>
          <p className="text-sm text-muted-foreground">
            {isSearchMode
              ? `"${searchQuery}" 검색 결과 영상 ${completedVideos.length}개, 클립 묶음 ${clipLibraries.length}개`
              : `영상 ${completedVideos.length}개, 클립 묶음 ${clipLibraries.length}개`}
          </p>
          <div className="mt-3 h-0.5 bg-gradient-to-r from-primary/70 via-primary/40 to-transparent rounded-full w-[calc(100%+12rem)]" />
        </div>
      </div>

      {hasLibraryItems ? (
        <div className="space-y-8">
        {completedVideos.length > 0 && (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {completedVideos.map((video, index) => {
            const matchedSegments = video.search?.matchedSegments ?? [];
            const matchedKeywords = video.search?.matchedKeywords ?? [];
            const matchTypes = video.search?.matchTypes ?? [];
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
                  <div className="absolute bottom-2 right-2 flex items-center gap-1">
                    {video.result?.metadata?.source_cloud === 'dropbox' ? (
                      <div className="bg-black/60 backdrop-blur-sm text-white px-1.5 py-1 rounded" title="Dropbox">
                        <DropboxIcon className="w-3 h-3" />
                      </div>
                    ) : video.result?.metadata?.source_cloud === 'google_drive' ? (
                      <div className="bg-black/60 backdrop-blur-sm text-white px-1.5 py-1 rounded" title="Google Drive">
                        <GoogleDriveIcon className="w-3 h-3" />
                      </div>
                    ) : (
                      <div className="bg-black/60 backdrop-blur-sm text-white text-xs px-2 py-1 rounded opacity-70">
                        local
                      </div>
                    )}
                    <div className="bg-black/60 backdrop-blur-sm text-white text-xs px-2 py-1 rounded">
                      {formatFileSize(video.fileSize)}
                    </div>
                  </div>
                  {video.result?.metadata?.duration !== undefined && (
                    <div className="absolute bottom-2 left-2 bg-black/60 backdrop-blur-sm text-white text-xs px-2 py-1 rounded">
                      {formatTime(video.result.metadata.duration)}
                    </div>
                  )}
                </div>

                <div className="p-4">
                  {isSearchMode && matchTypes.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 mb-2">
                      {matchTypes.map((type) => (
                        <span key={type} className="text-[11px] uppercase tracking-wide bg-secondary text-secondary-foreground rounded-full px-2 py-0.5">
                          {type}
                        </span>
                      ))}
                    </div>
                  )}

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

                  <div className="mb-3">
                    <select
                      value={video.folderId ?? ""}
                      onClick={(e) => e.stopPropagation()}
                      onChange={(e) => onVideoMove(video, e.target.value || null)}
                      className="w-full h-8 rounded-md border border-border bg-background px-2 text-xs text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
                    >
                      <option value="">Unfiled</option>
                      {folders.map(folder => (
                        <option key={folder.id} value={folder.id}>{folder.name}</option>
                      ))}
                    </select>
                  </div>

                  {isSearchMode && matchedKeywords.length > 0 && (
                    <div className="mt-2 max-h-16 overflow-y-auto pr-1">
                      <div className="flex flex-wrap gap-1.5">
                        {matchedKeywords.map((kw, i) => (
                          <span key={i} className="text-xs bg-primary/10 text-primary rounded-full px-2 py-0.5">
                            {kw}
                          </span>
                        ))}
                      </div>
                    </div>
                  )}

                  {isSearchMode && matchedSegments.length > 0 ? (
                    <div className="mt-3 max-h-44 overflow-y-auto pr-1 space-y-2">
                      {matchedSegments.map((segment) => (
                        <div key={`${video.id}-${segment.id}-${segment.start}`} className="bg-primary/10 border border-primary/20 rounded px-3 py-2">
                          <p className="text-xs text-primary mb-1">{formatTime(segment.start)}</p>
                          <p className="text-xs text-muted-foreground line-clamp-3 leading-relaxed">
                            {segment.text.trim()}
                          </p>
                          <button
                            onClick={(e) => {
                              e.stopPropagation();
                              addSegmentToDraft(video, segment);
                            }}
                            className="mt-2 inline-flex items-center gap-1.5 rounded-md border border-primary/20 px-2 py-1 text-xs text-primary hover:bg-primary/10"
                          >
                            <Scissors className="h-3.5 w-3.5" />
                            담기
                          </button>
                        </div>
                      ))}
                    </div>
                  ) : !isSearchMode && mvk.length > 0 ? (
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
        )}

        {clipLibraries.length > 0 && (
          <div className="space-y-3">
            <div>
              <h3 className="text-xl tracking-wide">클립 라이브러리</h3>
              <p className="text-sm text-muted-foreground">생성된 클립 묶음 {clipLibraries.length}개</p>
            </div>
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
              {clipLibraries.map((library, index) => {
                const firstItem = library.items[0];
                const itemCount = library.items.length;
                return (
                  <motion.div
                    key={library.id}
                    initial={{ opacity: 0, y: 20 }}
                    animate={{ opacity: 1, y: 0 }}
                    transition={{ delay: index * 0.04 }}
                    onClick={() => setSelectedClipLibrary(library)}
                    className="cursor-pointer bg-card rounded-lg border border-border hover:border-primary/50 hover:shadow-md transition-all duration-300"
                  >
                    <div className="relative bg-muted aspect-video overflow-hidden rounded-t-lg">
                      {firstItem?.video?.thumbnail_url ? (
                        <img
                          src={firstItem.video.thumbnail_url}
                          alt={library.title}
                          className="w-full h-full object-cover"
                        />
                      ) : (
                        <div className="w-full h-full flex items-center justify-center">
                          <Scissors className="w-14 h-14 text-foreground/10" />
                        </div>
                      )}
                      <div className="absolute inset-0 bg-gradient-to-t from-black/55 to-transparent" />
                      <div className="absolute top-2 left-2 bg-primary/90 text-primary-foreground text-xs px-2 py-1 rounded">
                        {itemCount} clips
                      </div>
                    </div>

                    <div className="p-4 space-y-3">
                      <div className="flex items-start gap-2">
                        <div className="min-w-0 flex-1">
                          <h3 className="truncate text-lg font-medium">{library.title}</h3>
                        </div>
                        <button
                          onClick={(e) => {
                            e.stopPropagation();
                            onClipLibraryDelete(library);
                          }}
                          className="w-7 h-7 flex items-center justify-center rounded hover:bg-red-100 transition-colors text-muted-foreground hover:text-red-500"
                          title="클립 라이브러리 삭제"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>

                      <select
                        value={library.folder_id ?? ""}
                        onClick={(e) => e.stopPropagation()}
                        onChange={(e) => onClipLibraryMove(library, e.target.value || null)}
                        className="w-full h-8 rounded-md border border-border bg-background px-2 text-xs text-muted-foreground focus:outline-none focus:ring-1 focus:ring-primary/50"
                      >
                        <option value="">Unfiled</option>
                        {folders.map(folder => (
                          <option key={folder.id} value={folder.id}>{folder.name}</option>
                        ))}
                      </select>

                      {library.description && (
                        <p className="text-sm text-muted-foreground leading-relaxed line-clamp-3">
                          {library.description}
                        </p>
                      )}
                      <div className="space-y-1">
                        {library.items.slice(0, 3).map((item) => (
                          <p key={item.id} className="text-xs text-muted-foreground line-clamp-1">
                            <span className="font-mono text-primary">{formatTime(item.start_time)}</span>
                            {" "}
                            {(item.transcript_text || item.video?.filename || "").trim()}
                          </p>
                        ))}
                      </div>
                      {library.keywords && library.keywords.length > 0 && (
                        <div className="flex flex-wrap gap-1.5">
                          {library.keywords.map(keyword => (
                            <span key={keyword} className="text-xs bg-primary/10 text-primary rounded-full px-2 py-0.5">
                              {keyword}
                            </span>
                          ))}
                        </div>
                      )}
                    </div>
                  </motion.div>
                );
              })}
            </div>
          </div>
        )}

        </div>
      ) : videos.length > 0 || isSearchMode ? (
        <div className="text-center py-16 text-muted-foreground">
          <Search className="w-16 h-16 mx-auto mb-4 opacity-20" />
          <p>{isSearchMode ? "검색 결과가 없습니다" : "표시할 영상이 없습니다"}</p>
          <p className="text-sm mt-1">{isSearchMode ? "다른 키워드로 검색해보세요" : "영상을 업로드하면 자동으로 분석이 시작됩니다"}</p>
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

      <Dialog open={!!selectedClipLibrary} onOpenChange={(open) => {
        if (!open) {
          setSelectedClipLibrary(null);
          setIsEditingClipLibrary(false);
          setClipLibraryError(null);
        }
      }}>
        <DialogContent className="max-w-4xl bg-card border-border text-foreground max-h-[90vh]">
          <DialogHeader>
            <div className="flex items-start justify-between gap-3">
              <DialogTitle className="text-2xl tracking-wide flex min-w-0 items-center gap-3">
                <Scissors className="w-6 h-6 shrink-0 text-primary" />
                <span className="truncate">{selectedClipLibrary?.title}</span>
              </DialogTitle>
              {selectedClipLibrary && (
                <div className="flex shrink-0 gap-2">
                  {isEditingClipLibrary ? (
                    <>
                      <button
                        onClick={saveClipLibraryEdit}
                        className="inline-flex h-8 items-center gap-1.5 rounded-md bg-primary px-3 text-xs text-primary-foreground hover:bg-primary/90"
                      >
                        <Save className="h-3.5 w-3.5" />
                        저장
                      </button>
                      <button
                        onClick={() => {
                          setIsEditingClipLibrary(false);
                          setClipLibraryError(null);
                        }}
                        className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border px-3 text-xs text-muted-foreground hover:bg-muted"
                      >
                        <X className="h-3.5 w-3.5" />
                        취소
                      </button>
                    </>
                  ) : (
                    <button
                      onClick={() => openClipLibraryEditor(selectedClipLibrary)}
                      className="inline-flex h-8 items-center gap-1.5 rounded-md border border-border px-3 text-xs text-muted-foreground hover:bg-muted hover:text-foreground"
                    >
                      <Pencil className="h-3.5 w-3.5" />
                      편집
                    </button>
                  )}
                </div>
              )}
            </div>
          </DialogHeader>

          {selectedClipLibrary && (
            <div className="space-y-5 overflow-y-auto max-h-[calc(90vh-8rem)] pr-1">
              {clipLibraryError && (
                <p className="rounded-md border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-500">
                  {clipLibraryError}
                </p>
              )}
              {isEditingClipLibrary && (
                <div className="rounded-lg border border-border bg-muted p-4 space-y-3">
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">제목</label>
                    <input
                      value={clipLibraryDraft.title}
                      onChange={(e) => setClipLibraryDraft(prev => ({ ...prev, title: e.target.value }))}
                      className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">설명</label>
                    <textarea
                      value={clipLibraryDraft.description}
                      onChange={(e) => setClipLibraryDraft(prev => ({ ...prev, description: e.target.value }))}
                      className="h-24 w-full resize-none rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">선정 이유</label>
                    <textarea
                      value={clipLibraryDraft.selectionReason}
                      onChange={(e) => setClipLibraryDraft(prev => ({ ...prev, selectionReason: e.target.value }))}
                      className="h-20 w-full resize-none rounded-md border border-border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-xs text-muted-foreground">키워드</label>
                    <input
                      value={clipLibraryDraft.keywords}
                      onChange={(e) => setClipLibraryDraft(prev => ({ ...prev, keywords: e.target.value }))}
                      placeholder="쉼표로 구분"
                      className="h-9 w-full rounded-md border border-border bg-background px-3 text-sm focus:outline-none focus:ring-1 focus:ring-primary/50"
                    />
                  </div>
                </div>
              )}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                <div className="rounded-lg border border-border bg-muted p-4">
                  <p className="text-xs text-muted-foreground mb-1">클립 수</p>
                  <p className="text-lg font-medium">{selectedClipLibrary.items.length}개</p>
                </div>
                <div className="rounded-lg border border-border bg-muted p-4">
                  <p className="text-xs text-muted-foreground mb-1">생성 방식</p>
                  <p className="text-lg font-medium">{selectedClipLibrary.generation_source === "ai" ? "AI" : "Manual"}</p>
                </div>
                <div className="rounded-lg border border-border bg-muted p-4">
                  <p className="text-xs text-muted-foreground mb-1">생성일</p>
                  <p className="text-sm font-medium">
                    {selectedClipLibrary.created_at ? new Date(selectedClipLibrary.created_at).toLocaleString() : "-"}
                  </p>
                </div>
              </div>

              {!isEditingClipLibrary && selectedClipLibrary.description && (
                <div className="rounded-lg border border-border bg-muted p-4">
                  <p className="text-xs text-muted-foreground mb-2">설명</p>
                  <p className="text-sm leading-relaxed text-muted-foreground">{selectedClipLibrary.description}</p>
                </div>
              )}

              {!isEditingClipLibrary && selectedClipLibrary.selection_reason && (
                <div className="rounded-lg border border-border bg-muted p-4">
                  <p className="text-xs text-muted-foreground mb-2">선정 이유</p>
                  <p className="text-sm leading-relaxed text-muted-foreground">{selectedClipLibrary.selection_reason}</p>
                </div>
              )}

              {!isEditingClipLibrary && selectedClipLibrary.keywords && selectedClipLibrary.keywords.length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {selectedClipLibrary.keywords.map(keyword => (
                    <span key={keyword} className="text-xs bg-primary/10 text-primary rounded-full px-2 py-0.5">
                      {keyword}
                    </span>
                  ))}
                </div>
              )}

              <div className="space-y-3">
                <div>
                  <h3 className="text-lg tracking-wide">포함된 클립</h3>
                  <p className="text-sm text-muted-foreground">각 클립의 원본 영상과 저장 위치입니다.</p>
                </div>
                <div className="space-y-3">
                  {selectedClipLibrary.items.map((item, index) => (
                    <div
                      key={item.id}
                      onClick={() => {
                        if (!isEditingClipLibrary) onClipLibraryItemOpen(item);
                      }}
                      className={`block w-full rounded-lg border border-border bg-muted p-3 text-left transition-colors ${
                        isEditingClipLibrary ? "" : "cursor-pointer hover:border-primary/50 hover:bg-primary/5"
                      }`}
                    >
                      <div className="flex gap-3">
                        <div className="h-20 w-32 shrink-0 overflow-hidden rounded bg-background">
                          {item.video?.thumbnail_url ? (
                            <img src={item.video.thumbnail_url} alt={item.video.filename} className="h-full w-full object-cover" />
                          ) : (
                            <div className="flex h-full w-full items-center justify-center">
                              <FileVideo className="h-8 w-8 text-foreground/20" />
                            </div>
                          )}
                        </div>
                        <div className="min-w-0 flex-1 space-y-2">
                          <div className="flex items-start justify-between gap-3">
                            <div className="min-w-0">
                              <p className="truncate text-sm font-medium">{item.video?.filename ?? "원본 영상 없음"}</p>
                              <p className="font-mono text-xs text-primary">
                                {formatTime(item.start_time)} - {formatTime(item.end_time)}
                              </p>
                            </div>
                            <div className="flex shrink-0 items-center gap-1 rounded border border-border bg-background px-2 py-1 text-xs text-muted-foreground">
                              {sourceIcon(item.video?.source_cloud)}
                              {sourceLabel(item.video?.source_cloud)}
                            </div>
                          </div>

                          {isEditingClipLibrary && (
                            <div className="flex gap-1">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  moveClipLibraryItem(item.id, -1);
                                }}
                                disabled={index === 0}
                                className="flex h-7 w-7 items-center justify-center rounded border border-border bg-background text-muted-foreground hover:text-foreground disabled:opacity-40"
                                title="위로 이동"
                              >
                                <ArrowUp className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  moveClipLibraryItem(item.id, 1);
                                }}
                                disabled={index === selectedClipLibrary.items.length - 1}
                                className="flex h-7 w-7 items-center justify-center rounded border border-border bg-background text-muted-foreground hover:text-foreground disabled:opacity-40"
                                title="아래로 이동"
                              >
                                <ArrowDown className="h-3.5 w-3.5" />
                              </button>
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  deleteClipLibraryItem(item.id);
                                }}
                                disabled={selectedClipLibrary.items.length <= 1}
                                className="flex h-7 w-7 items-center justify-center rounded border border-border bg-background text-muted-foreground hover:bg-red-500/10 hover:text-red-500 disabled:opacity-40"
                                title="클립 제거"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                            </div>
                          )}

                          {item.transcript_text && (
                            <p className="line-clamp-3 text-sm leading-relaxed text-muted-foreground">{item.transcript_text}</p>
                          )}
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}
        </DialogContent>
      </Dialog>
    </div>
  );
}
