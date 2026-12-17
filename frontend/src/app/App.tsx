import { useState, useCallback, useRef, useEffect } from "react";
import { VideoUpload } from "./components/VideoUpload";
import type { UploadOptions } from "./components/UploadModal";
import { AnalysisSidebar } from "./components/AnalysisSidebar";
import { VideoDetailModal } from "./components/VideoDetailModal";
import { VideoLibrary } from "./components/VideoLibrary";
import { ClipDraftTray } from "./components/ClipDraftTray";
import type { Video, AnalysisStatus, Segment, Folder, ClipDraft, ClipLibrary, ClipLibraryItem, ClipRange, CurrentUser } from "./types";
import { Logo } from "./components/Logo";
import { Input } from "./components/ui/input";
import { LogOut, Pencil, Plus, Search, Trash2 } from "lucide-react";
import { motion } from "motion/react";

interface CloudStatus {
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
  const [clipLibraries, setClipLibraries] = useState<ClipLibrary[]>([]);
  const [clipDrafts, setClipDrafts] = useState<ClipDraft[]>([]);
  const [searchResults, setSearchResults] = useState<Video[] | null>(null);
  const [searchError, setSearchError] = useState<string | null>(null);
  const [selectedVideo, setSelectedVideo] = useState<Video | null>(null);
  const [focusedClipRange, setFocusedClipRange] = useState<ClipRange | null>(null);
  const [isDetailOpen, setIsDetailOpen] = useState(false);
  const [searchQuery, setSearchQuery] = useState("");
  const [folders, setFolders] = useState<Folder[]>([]);
  const [selectedFolderId, setSelectedFolderId] = useState<string>("all");
  const [dropboxStatus, setDropboxStatus] = useState<CloudStatus | null>(null);
  const [googleDriveStatus, setGoogleDriveStatus] = useState<CloudStatus | null>(null);
  const [currentUser, setCurrentUser] = useState<CurrentUser | null>(null);
  const [authReady, setAuthReady] = useState(false);
  const pollingRefs = useRef<Record<string, ReturnType<typeof setInterval>>>({});
  const uploadFolderId = selectedFolderId === "all" || selectedFolderId === "unfiled" ? null : selectedFolderId;

  const fetchCurrentUser = useCallback(() => {
    fetch(`${API_BASE}/auth/me`)
      .then(res => res.json())
      .then((data: { user: CurrentUser | null }) => {
        setCurrentUser(data.user);
        setAuthReady(true);
      })
      .catch(() => setAuthReady(true));
  }, []);

  useEffect(() => {
    fetchCurrentUser();
    const params = new URLSearchParams(window.location.search);
    if (params.has("auth")) {
      window.history.replaceState({}, "", window.location.pathname);
    }
  }, [fetchCurrentUser]);

  // 초기 진입 시 분석 완료된 영상 목록을 가져온다.
  const loadVideos = useCallback(() => {
    if (!currentUser) return;
    const params = selectedFolderId === "all" ? "" : `?folder_id=${encodeURIComponent(selectedFolderId)}`;
    fetch(`${API_BASE}/videos${params}`)
      .then(res => res.json())
      .then((data: Array<{video_id: string; folder_id?: string | null; filename: string; file_size: number; status: string; result: Video['result']}>) => {
        const loaded: Video[] = data.map(v => ({
          id: v.video_id,
          folderId: v.folder_id ?? null,
          filename: v.filename,
          fileSize: v.file_size,
          status: 'done',
          progress: 100,
          result: v.result,
        }));
        setVideos(loaded);
      })
      .catch(() => {});
  }, [currentUser, selectedFolderId]);

  const loadFolders = useCallback(() => {
    if (!currentUser) return;
    fetch(`${API_BASE}/folders`)
      .then(res => res.json())
      .then((data: Folder[]) => setFolders(data))
      .catch(() => {});
  }, [currentUser]);

  const loadClipLibraries = useCallback(() => {
    if (!currentUser) return;
    const params = selectedFolderId === "all" ? "" : `?folder_id=${encodeURIComponent(selectedFolderId)}`;
    fetch(`${API_BASE}/clip-libraries${params}`)
      .then(res => res.json())
      .then((data: ClipLibrary[]) => setClipLibraries(data))
      .catch(() => {});
  }, [currentUser, selectedFolderId]);

  useEffect(() => {
    loadVideos();
  }, [loadVideos]);

  useEffect(() => {
    loadFolders();
  }, [loadFolders]);

  useEffect(() => {
    loadClipLibraries();
  }, [loadClipLibraries]);

  // Dropbox 버튼 상태와 계정명을 그리기 위한 상태 조회다.
  const fetchDropboxStatus = useCallback(() => {
    if (!currentUser) return;
    fetch(`${API_BASE}/auth/dropbox/status`)
      .then(res => res.json())
      .then((data: CloudStatus) => setDropboxStatus(data))
      .catch(() => {});
  }, [currentUser]);

  const fetchGoogleDriveStatus = useCallback(() => {
    if (!currentUser) return;
    fetch(`${API_BASE}/auth/google-drive/status`)
      .then(res => res.json())
      .then((data: CloudStatus) => setGoogleDriveStatus(data))
      .catch(() => {});
  }, [currentUser]);

  useEffect(() => {
    fetchDropboxStatus();
    fetchGoogleDriveStatus();

    // OAuth callback 이후 붙는 쿼리스트링을 지우고 상태를 다시 동기화한다.
    const params = new URLSearchParams(window.location.search);
    if (params.has("dropbox") || params.has("google_drive")) {
      window.history.replaceState({}, "", window.location.pathname);
      fetchDropboxStatus();
      fetchGoogleDriveStatus();
    }
  }, [fetchDropboxStatus, fetchGoogleDriveStatus]);

  useEffect(() => {
    const query = searchQuery.trim();
    if (!currentUser || !query) {
      setSearchResults(null);
      setSearchError(null);
      return;
    }

    // 타이핑 중 매 요청을 막기 위해 짧은 debounce를 둔다.
    const timer = setTimeout(() => {
      const folderParam = selectedFolderId === "all" ? "" : `&folder_id=${encodeURIComponent(selectedFolderId)}`;
      fetch(`${API_BASE}/search?q=${encodeURIComponent(query)}${folderParam}`)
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
          folder_id?: string | null;
          status: string;
          result: Video["result"];
          match_types?: string[];
          matched_keywords?: string[];
          matched_segments?: Segment[];
        }>) => {
          const loaded: Video[] = data.map(v => ({
            id: v.video_id,
            folderId: v.folder_id ?? null,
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
  }, [currentUser, searchQuery, selectedFolderId]);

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
          updateVideo(videoId, { status, progress, result: data.result, folderId: data.folder_id ?? undefined });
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
      folderId: options.folderId,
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
      if (options.folderId) formData.append("folder_id", options.folderId);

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
      folderId: options.folderId,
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
      if (options.folderId) formData.append("folder_id", options.folderId);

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

  const handleGoogleDriveAnalyze = useCallback(async (file: { id: string; name: string }, options: UploadOptions) => {
    const tempId = `temp-${Date.now()}`;
    const newVideo: Video = {
      id: tempId,
      folderId: options.folderId,
      filename: file.name,
      fileSize: 0,
      status: 'uploading',
      progress: STATUS_PROGRESS.uploading,
    };
    setVideos(prev => [newVideo, ...prev]);

    try {
      const formData = new FormData();
      formData.append("file_id", file.id);
      formData.append("filename", file.name);
      formData.append("transcribe", String(options.transcribe));
      if (options.transcribe) {
        formData.append("audio_format", options.audioFormat);
        formData.append("language", options.language);
        formData.append("analysis_language", options.analysisLanguage);
        if (options.prompt) formData.append("prompt", options.prompt);
      }
      if (!options.transcribe && options.note) formData.append("note", options.note);
      if (options.folderId) formData.append("folder_id", options.folderId);

      const res = await fetch(`${API_BASE}/google-drive/analyze`, {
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

  const handleFolderCreate = useCallback(async () => {
    const name = window.prompt("새 폴더 이름");
    if (!name?.trim()) return;
    const res = await fetch(`${API_BASE}/folders`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    if (res.ok) {
      const folder: Folder = await res.json();
      setFolders(prev => [...prev, folder].sort((a, b) => a.name.localeCompare(b.name)));
      setSelectedFolderId(folder.id);
    }
  }, []);

  const handleFolderRename = useCallback(async (folder: Folder) => {
    const name = window.prompt("폴더 이름 변경", folder.name);
    if (!name?.trim() || name.trim() === folder.name) return;
    const res = await fetch(`${API_BASE}/folders/${folder.id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: name.trim() }),
    });
    if (res.ok) {
      const updated: Folder = await res.json();
      setFolders(prev => prev.map(item => item.id === updated.id ? updated : item).sort((a, b) => a.name.localeCompare(b.name)));
    }
  }, []);

  const handleFolderDelete = useCallback(async (folder: Folder) => {
    if (!window.confirm(`"${folder.name}" 폴더를 삭제할까요? 영상과 클립 묶음은 Unfiled로 이동합니다.`)) return;
    const res = await fetch(`${API_BASE}/folders/${folder.id}`, { method: "DELETE" });
    if (!res.ok) return;
      setFolders(prev => prev.filter(item => item.id !== folder.id));
    if (selectedFolderId === folder.id) {
      setSelectedFolderId("all");
    }
    loadVideos();
    loadClipLibraries();
  }, [loadClipLibraries, loadVideos, selectedFolderId]);

  const handleVideoMove = useCallback(async (video: Video, folderId: string | null) => {
    const res = await fetch(`${API_BASE}/videos/${video.id}/folder`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder_id: folderId }),
    });
    if (!res.ok) return;
    setVideos(prev => prev.map(v => v.id === video.id ? { ...v, folderId } : v));
    setSearchResults(prev => prev?.map(v => v.id === video.id ? { ...v, folderId } : v) ?? null);
    if (selectedFolderId !== "all") {
      loadVideos();
    }
  }, [loadVideos, selectedFolderId]);

  const handleClipLibraryMove = useCallback(async (library: ClipLibrary, folderId: string | null) => {
    const res = await fetch(`${API_BASE}/clip-libraries/${library.id}/folder`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ folder_id: folderId }),
    });
    if (!res.ok) return;
    setClipLibraries(prev => prev.map(item => item.id === library.id ? { ...item, folder_id: folderId } : item));
    if (selectedFolderId !== "all") {
      loadClipLibraries();
    }
  }, [loadClipLibraries, selectedFolderId]);

  const handleClipLibraryDelete = useCallback(async (library: ClipLibrary) => {
    const res = await fetch(`${API_BASE}/clip-libraries/${library.id}`, { method: "DELETE" });
    if (!res.ok) return;
    setClipLibraries(prev => prev.filter(item => item.id !== library.id));
  }, []);

  const handleClipLibraryUpdated = useCallback((library: ClipLibrary) => {
    setClipLibraries(prev => prev.map(item => item.id === library.id ? library : item));
  }, []);

  const handleClipDraftAdd = useCallback((draft: ClipDraft) => {
    setClipDrafts(prev => {
      if (prev.some(item => item.id === draft.id)) return prev;
      return [...prev, draft];
    });
  }, []);

  const handleClipDraftRemove = useCallback((draftId: string) => {
    setClipDrafts(prev => prev.filter(item => item.id !== draftId));
  }, []);

  const handleClipLibraryCreate = useCallback(async (payload: { title: string; description: string; folderId: string | null; useAi: boolean }) => {
    const res = await fetch(`${API_BASE}/clip-libraries`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title: payload.title,
        description: payload.description,
        folder_id: payload.folderId,
        use_ai: payload.useAi,
        items: clipDrafts.map(draft => ({
          video_id: draft.videoId,
          start_time: draft.startTime,
          end_time: draft.endTime,
          transcript_text: draft.transcriptText,
        })),
      }),
    });
    if (!res.ok) {
      const data = await res.json().catch(() => ({}));
      throw new Error(data.detail ?? "클립 라이브러리 생성에 실패했습니다.");
    }
    const library: ClipLibrary = await res.json();
    setClipLibraries(prev => [library, ...prev]);
    setClipDrafts([]);
    loadClipLibraries();
  }, [clipDrafts, loadClipLibraries]);

  const handleVideoClick = useCallback((video: Video) => {
    if (video.status === 'completed' || video.status === 'done') {
      setSelectedVideo(video);
      setFocusedClipRange(null);
      setIsDetailOpen(true);
    }
  }, []);

  const handleClipLibraryItemOpen = useCallback(async (item: ClipLibraryItem) => {
    const existingVideo = [...videos, ...(searchResults ?? [])].find(video => video.id === item.video_id);
    const clipRange = { startTime: item.start_time, endTime: item.end_time };

    if (existingVideo) {
      setSelectedVideo(existingVideo);
      setFocusedClipRange(clipRange);
      setIsDetailOpen(true);
      return;
    }

    try {
      const res = await fetch(`${API_BASE}/videos/${item.video_id}`);
      if (!res.ok) return;
      const data: {video_id: string; folder_id?: string | null; filename: string; file_size: number; status: string; result: Video['result']} = await res.json();
      setSelectedVideo({
        id: data.video_id,
        folderId: data.folder_id ?? null,
        filename: data.filename,
        fileSize: data.file_size,
        status: 'done',
        progress: 100,
        result: data.result,
      });
      setFocusedClipRange(clipRange);
      setIsDetailOpen(true);
    } catch {
      // 상세 전환 실패는 현재 화면을 유지한다.
    }
  }, [searchResults, videos]);

  const handleLogout = useCallback(async () => {
    await fetch(`${API_BASE}/auth/logout`, { method: "POST" });
    setCurrentUser(null);
    setVideos([]);
    setClipLibraries([]);
    setClipDrafts([]);
    setSearchResults(null);
    setSearchQuery("");
    setFolders([]);
    setSelectedFolderId("all");
    setDropboxStatus(null);
    setGoogleDriveStatus(null);
  }, []);

  const isUploading = videos.some(v =>
    ['uploading', 'extracting', 'transcribing'].includes(v.status)
  );
  // 검색어가 있으면 검색 결과를, 없으면 전체 라이브러리를 메인 뷰에 사용한다.
  const libraryVideos = searchQuery.trim() ? (searchResults ?? []) : videos;
  const visibleClipLibraries = clipLibraries.filter(library => {
    const query = searchQuery.trim().toLowerCase();
    if (!query) return true;
    return [
      library.title,
      library.description,
      ...(library.keywords ?? []),
      ...library.items.flatMap(item => [
        item.transcript_text,
        item.video?.filename,
      ]),
    ].some(value => (value ?? "").toLowerCase().includes(query));
  });

  if (!authReady) {
    return (
      <div className="min-h-screen bg-background text-foreground">
        <div className="flex min-h-screen items-center justify-center">
          <div className="h-10 w-10 rounded-full border-2 border-primary/30 border-t-primary animate-spin" />
        </div>
      </div>
    );
  }

  if (!currentUser) {
    return (
      <div className="min-h-screen bg-background text-foreground">
        <div className="flex min-h-screen flex-col items-center justify-center px-6">
          <div className="mb-8">
            <Logo />
          </div>
          <div className="w-full max-w-sm border border-border bg-card px-6 py-7">
            <h1 className="mb-2 text-2xl font-semibold">로그인</h1>
            <p className="mb-6 text-sm text-muted-foreground">
              Google 계정으로 VidSearch 라이브러리에 접속합니다.
            </p>
            <button
              onClick={() => { window.location.href = `${API_BASE}/auth/google/login`; }}
              className="flex h-11 w-full items-center justify-center gap-2 rounded-md border border-border bg-background px-4 text-sm font-medium transition-colors hover:bg-muted"
            >
              <span className="text-base font-semibold">G</span>
              Google로 계속하기
            </button>
          </div>
        </div>
      </div>
    );
  }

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
              onGoogleDriveAnalyze={handleGoogleDriveAnalyze}
              folders={folders}
              selectedFolderId={uploadFolderId}
              dropboxStatus={dropboxStatus}
              googleDriveStatus={googleDriveStatus}
              onDropboxStatusChange={fetchDropboxStatus}
              onGoogleDriveStatusChange={fetchGoogleDriveStatus}
              disabled={isUploading}
            />
            <div className="flex items-center gap-2 border-l border-border pl-4">
              {currentUser.picture_url ? (
                <img
                  src={currentUser.picture_url}
                  alt=""
                  className="h-8 w-8 rounded-full"
                />
              ) : (
                <div className="flex h-8 w-8 items-center justify-center rounded-full bg-muted text-xs font-medium">
                  {(currentUser.name || currentUser.email).slice(0, 1).toUpperCase()}
                </div>
              )}
              <div className="hidden max-w-[160px] text-right text-xs md:block">
                <div className="truncate text-foreground">{currentUser.name || currentUser.email}</div>
                <div className="truncate text-muted-foreground">{currentUser.email}</div>
              </div>
              <button
                onClick={handleLogout}
                className="flex h-8 w-8 items-center justify-center rounded border border-border hover:bg-muted"
                title="로그아웃"
              >
                <LogOut className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>
      </motion.header>

      <div className="flex">
        <aside className="hidden lg:block w-56 shrink-0 border-r border-border min-h-[calc(100vh-61px)] px-4 py-4">
          <div className="flex items-center justify-between mb-3">
            <h2 className="text-sm font-medium text-muted-foreground">Folders</h2>
            <button
              onClick={handleFolderCreate}
              className="flex h-7 w-7 items-center justify-center rounded border border-border hover:bg-muted"
              title="폴더 생성"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="space-y-1">
            {[
              { id: "all", name: "All" },
              { id: "unfiled", name: "Unfiled" },
            ].map(folder => (
              <div
                key={folder.id}
                className={`group flex items-center rounded-md text-sm transition-colors ${
                  selectedFolderId === folder.id
                    ? "bg-primary/10 text-primary"
                    : "hover:bg-muted text-muted-foreground hover:text-foreground"
                }`}
              >
                <button
                  onClick={() => setSelectedFolderId(folder.id)}
                  className="min-w-0 flex-1 truncate px-3 py-2 text-left"
                >
                  {folder.name}
                </button>
              </div>
            ))}
            {folders.map(folder => (
              <div
                key={folder.id}
                className={`group flex items-center rounded-md text-sm transition-colors ${
                  selectedFolderId === folder.id
                    ? "bg-primary/10 text-primary"
                    : "hover:bg-muted text-muted-foreground hover:text-foreground"
                }`}
              >
                <button
                  onClick={() => setSelectedFolderId(folder.id)}
                  className="min-w-0 flex-1 truncate px-3 py-2 text-left"
                >
                  {folder.name}
                </button>
                <div className="flex pr-1 opacity-0 transition-opacity group-hover:opacity-100">
                  <button
                    onClick={() => handleFolderRename(folder)}
                    className="flex h-7 w-7 items-center justify-center rounded hover:bg-background/70"
                    title="폴더 이름 변경"
                  >
                    <Pencil className="h-3.5 w-3.5" />
                  </button>
                  <button
                    onClick={() => handleFolderDelete(folder)}
                    className="flex h-7 w-7 items-center justify-center rounded hover:bg-red-500/10 hover:text-red-500"
                    title="폴더 삭제"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                  </button>
                </div>
              </div>
            ))}
          </div>
        </aside>
        <main className="flex-1 px-8 py-4 xl:mr-96 lg:mr-80 md:mr-72 mr-0">
          <motion.div
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            transition={{ delay: 0.2 }}
          >
            <VideoLibrary
              videos={libraryVideos}
              clipLibraries={visibleClipLibraries}
              folders={folders}
              onVideoClick={handleVideoClick}
              onVideoDelete={handleVideoDelete}
              onVideoMove={handleVideoMove}
              onClipLibraryMove={handleClipLibraryMove}
              onClipLibraryDelete={handleClipLibraryDelete}
              onClipLibraryUpdated={handleClipLibraryUpdated}
              onClipDraftAdd={handleClipDraftAdd}
              onClipLibraryItemOpen={handleClipLibraryItemOpen}
              searchQuery={searchQuery}
            />
            {searchError && (
              <p className="mt-4 text-sm text-red-500">{searchError}</p>
            )}
          </motion.div>
        </main>

        <AnalysisSidebar videos={videos} onVideoClick={handleVideoClick} onVideoDone={handleVideoDone} />
      </div>

      <VideoDetailModal
        video={selectedVideo}
        focusedClipRange={focusedClipRange}
        open={isDetailOpen}
        onClipDraftAdd={handleClipDraftAdd}
        onVideoUpdate={(updated) => {
          setSelectedVideo(updated);
          updateVideo(updated.id, { result: updated.result });
        }}
        onClose={() => {
          setIsDetailOpen(false);
          setSelectedVideo(null);
          setFocusedClipRange(null);
          loadClipLibraries();
        }}
      />
      <ClipDraftTray
        drafts={clipDrafts}
        folders={folders}
        selectedFolderId={selectedFolderId}
        onRemove={handleClipDraftRemove}
        onClear={() => setClipDrafts([])}
        onCreate={handleClipLibraryCreate}
      />
    </div>
  );
}
