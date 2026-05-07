import type { Video, Segment } from "../types";
import { Dialog, DialogContent, DialogHeader, DialogTitle } from "./ui/dialog";
import { Separator } from "./ui/separator";
import { ScrollArea } from "./ui/scroll-area";
import { FileVideo, Clock, Sparkles } from "lucide-react";

interface VideoDetailModalProps {
  video: Video | null;
  open: boolean;
  onClose: () => void;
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

export function VideoDetailModal({ video, open, onClose }: VideoDetailModalProps) {
  if (!video) return null;

  return (
    <Dialog open={open} onOpenChange={onClose}>
      <DialogContent className="max-w-4xl bg-card border-border text-foreground max-h-[90vh]">
        <DialogHeader>
          <DialogTitle className="text-2xl tracking-wide flex items-center gap-3">
            <FileVideo className="w-6 h-6 text-primary" />
            {video.filename}
          </DialogTitle>
        </DialogHeader>

        <div className="space-y-6 overflow-y-auto max-h-[calc(90vh-8rem)] pr-1">
          {/* 메타데이터 */}
          <div className="grid grid-cols-3 gap-4 bg-muted rounded-lg p-4 border border-border">
            {video.result?.metadata?.duration !== undefined && (
              <div>
                <p className="text-xs text-muted-foreground mb-1">재생 시간</p>
                <p className="text-sm flex items-center gap-1">
                  <Clock className="w-3.5 h-3.5 text-primary" />
                  {formatTime(video.result.metadata.duration)}
                </p>
              </div>
            )}
            {video.result?.metadata?.codec && (
              <div>
                <p className="text-xs text-muted-foreground mb-1">코덱</p>
                <p className="text-sm">{video.result.metadata.codec}</p>
              </div>
            )}
            {video.result?.metadata?.width && video.result?.metadata?.height && (
              <div>
                <p className="text-xs text-muted-foreground mb-1">해상도</p>
                <p className="text-sm">{video.result.metadata.width}×{video.result.metadata.height}</p>
              </div>
            )}
            <div>
              <p className="text-xs text-muted-foreground mb-1">파일 크기</p>
              <p className="text-sm">{formatFileSize(video.fileSize)}</p>
            </div>
            {video.result?.metadata?.source_path && (
              <div className="col-span-3">
                <p className="text-xs text-muted-foreground mb-1">파일 경로</p>
                <p className="text-sm font-mono text-muted-foreground truncate">{video.result.metadata.source_path}</p>
              </div>
            )}
          </div>

          {video.result && (
            <>
              <Separator className="bg-border" />

              {/* LLM 분석 */}
              {(video.result.summary || (video.result.keywords && video.result.keywords.length > 0)) && (
                <>
                  <div>
                    <h3 className="text-lg mb-3 flex items-center gap-2">
                      <Sparkles className="w-4 h-4 text-primary" />
                      AI 분석
                    </h3>
                    <div className="bg-muted rounded-lg border border-border p-4 space-y-3">
                      {video.result.summary && (
                        <p className="text-sm text-muted-foreground leading-relaxed">{video.result.summary}</p>
                      )}
                      {video.result.mvk && video.result.mvk.length > 0 && (
                        <div className="flex flex-wrap gap-2 pt-1">
                          {video.result.mvk.map((kw, i) => (
                            <span key={i} className="text-xs bg-primary/20 text-primary font-medium rounded-full px-2.5 py-1">
                              ★ {kw}
                            </span>
                          ))}
                        </div>
                      )}
                      {video.result.keywords && video.result.keywords.length > 0 && (
                        <div className="flex flex-wrap gap-2">
                          {video.result.keywords
                            .filter(kw => !video.result!.mvk?.includes(kw))
                            .map((kw, i) => (
                              <span key={i} className="text-xs bg-primary/10 text-primary rounded-full px-2.5 py-1">
                                {kw}
                              </span>
                            ))}
                        </div>
                      )}
                    </div>
                  </div>
                  <Separator className="bg-border" />
                </>
              )}

              {/* 전사 세그먼트 */}
              <div>
                <h3 className="text-lg mb-3 flex items-center gap-2">
                  <span className="w-1 h-5 bg-primary rounded-full" />
                  전사 결과
                  <span className="text-sm text-muted-foreground font-normal ml-1">
                    ({video.result.segments.length}개 구간)
                  </span>
                </h3>
                <ScrollArea className="h-96 bg-muted rounded-lg border border-border">
                  <div className="p-4 space-y-3">
                    {video.result.segments.map((segment: Segment) => (
                      <div
                        key={segment.id}
                        className="flex gap-3 group hover:bg-foreground/[0.03] rounded-md p-2 -mx-2 transition-colors"
                      >
                        <span className="text-xs text-primary font-mono mt-0.5 shrink-0 w-20">
                          {formatTime(segment.start)}
                        </span>
                        <p className="text-sm text-muted-foreground leading-relaxed">
                          {segment.text.trim()}
                        </p>
                      </div>
                    ))}
                    {video.result.segments.length === 0 && (
                      <p className="text-sm text-muted-foreground text-center py-8">
                        전사된 내용이 없습니다.
                      </p>
                    )}
                  </div>
                </ScrollArea>
              </div>

              <Separator className="bg-border" />

              {/* 전체 텍스트 */}
              <div>
                <h3 className="text-lg mb-3 flex items-center gap-2">
                  <span className="w-1 h-5 bg-primary rounded-full" />
                  전체 텍스트
                </h3>
                <ScrollArea className="h-[65vh] bg-muted rounded-lg border border-border">
                  <div className="p-4 space-y-3">
                    {video.result.segments.map((segment: Segment) => (
                      <p key={segment.id} className="text-sm text-muted-foreground leading-relaxed">
                        {segment.text.trim()}
                      </p>
                    ))}
                  </div>
                </ScrollArea>
              </div>
            </>
          )}
        </div>
      </DialogContent>
    </Dialog>
  );
}
