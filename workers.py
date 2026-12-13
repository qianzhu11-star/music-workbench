'''
Function:
    Worker Threads for MusicdlGUI
Author:
    Zhenchao Jin
WeChat Official Account (微信公众号):
    Charles的皮卡丘
'''
import os
import uuid
import copy
import multiprocessing
import tempfile
import time
from collections import deque
from types import SimpleNamespace
from PyQt5.QtCore import QThread, pyqtSignal
from search_backend import search_source
from pathvalidate import sanitize_filepath
from logger import log_info, log_error, log_exception, log_debug
from library_store import archive_copy


class SearchWorker(QThread):
    """
    Background thread for searching music from multiple sources
    """
    finished_sig = pyqtSignal(str, list)  # source_name, results_list
    error_sig = pyqtSignal(str, str)  # source_name, error_msg
    client_ready_sig = pyqtSignal(object)  # music_client object

    def __init__(self, music_sources, keyword, settings):
        """
        Initialize search worker
        
        Args:
            music_sources (list): List of music source names to search
            keyword (str): Search keyword
            settings (dict): Application settings including cookies and work directory
        """
        super().__init__()
        self.music_sources = music_sources
        self.keyword = keyword
        self.settings = copy.deepcopy(settings)

    def run(self):
        """
        Execute search in background thread
        Emits finished_sig for successful searches and error_sig for failures
        """
        active = {}
        pending = deque(self.music_sources)
        clients = {}
        timeout = max(3, min(float(self.settings.get('search_timeout', 12)), 120))
        context = multiprocessing.get_context('spawn')
        try:
            with tempfile.TemporaryDirectory(prefix='music-search-') as scratch:
                try:
                    while pending or active:
                        if self.isInterruptionRequested():
                            break
                        parallelism = max(1, min(3, int(self.settings.get('search_parallelism', 2))))
                        while pending and len(active) < parallelism:
                            source = pending.popleft()
                            receiver, sender = context.Pipe(duplex=False)
                            process = context.Process(target=search_source,
                                args=(sender, source, self.keyword, self.settings, os.path.join(scratch, source)), daemon=True)
                            try:
                                process.start()
                            except Exception as error:
                                receiver.close()
                                process.close()
                                self.error_sig.emit(source, str(error))
                            else:
                                active[source] = (process, receiver, time.monotonic())
                            finally:
                                sender.close()
                        for source, (process, receiver, started) in list(active.items()):
                            message = None
                            if receiver.poll():
                                try:
                                    message = receiver.recv()
                                except EOFError:
                                    message = ('error', '来源进程已退出，请重试')
                            elif not process.is_alive():
                                message = ('error', '来源进程已退出，请重试')
                            elif time.monotonic() - started >= timeout:
                                message = ('error', f'已超过 {timeout:g} 秒，停止等待；可延长搜索时限后重试')
                            if message:
                                self._close_process(process, receiver)
                                del active[source]
                                if message[0] == 'result':
                                    clients[source] = SimpleNamespace(default_download_headers=message[2])
                                    self.client_ready_sig.emit(SimpleNamespace(music_clients=dict(clients)))
                                    self.finished_sig.emit(source, message[1])
                                else:
                                    self.error_sig.emit(source, message[1])
                        self.msleep(60)
                finally:
                    for process, receiver, _ in active.values():
                        self._close_process(process, receiver)
                    if self.isInterruptionRequested():
                        for source in list(active) + list(pending):
                            self.error_sig.emit(source, '已停止等待，已返回的结果仍可使用')
        except Exception as e:
            log_exception(f'SearchWorker 执行出错: {str(e)}')
            for source in list(active) + list(pending):
                self.error_sig.emit(source, str(e))

    @staticmethod
    def _close_process(process, receiver):
        if process.is_alive():
            process.terminate()
        process.join(timeout=0.5)
        if process.is_alive():
            process.kill()
            process.join()
        receiver.close()
        process.close()


class DownloadWorker(QThread):
    """
    Background thread for downloading music files
    """
    progress_sig = pyqtSignal(int, str)  # percentage, detailed_text
    finished_sig = pyqtSignal(bool, str, str)  # success, msg, file_path

    def __init__(self, song_info, download_dir, filename, music_client, library_dir=None):
        """
        Initialize download worker
        
        Args:
            song_info (dict): Song information including download URL and metadata
            download_dir (str): Directory to save the downloaded file
            filename (str): Filename for the downloaded file
            music_client: MusicClient instance for accessing download headers
        """
        super().__init__()
        self.song_info = song_info
        self.download_dir = download_dir
        self.filename = filename
        self.music_client = music_client
        self.library_dir = library_dir

    def run(self):
        """
        Execute download in background thread
        Emits progress_sig during download and finished_sig when complete
        """
        import requests
        partial_path = None
        completed_path = ''
        try:
            log_debug(f'DownloadWorker 开始执行，歌曲: {self.song_info.get("song_name", "Unknown")}')
            download_music_file_path = sanitize_filepath(os.path.join(self.download_dir, self.filename))
            
            # Handle duplicate filenames
            if os.path.exists(download_music_file_path):
                base_name = os.path.splitext(self.filename)[0]
                ext = self.song_info['ext']
                counter = 1
                while os.path.exists(download_music_file_path):
                    self.filename = f"{base_name} ({counter}).{ext}"
                    download_music_file_path = sanitize_filepath(os.path.join(self.download_dir, self.filename))
                    counter += 1

            headers = self.music_client.music_clients[self.song_info['source']].default_download_headers
            with requests.get(self.song_info['download_url'], headers=headers, stream=True, verify=False, timeout=60) as resp:
                if resp.status_code in (200, 206):  # 200 OK or 206 Partial Content
                    total_size = int(resp.headers.get('content-length', 0))
                    chunk_size = 1024 * 16  # 16KB chunks
                    download_size = 0
                    
                    partial_path = download_music_file_path + '.' + uuid.uuid4().hex + '.part'
                    with open(partial_path, 'xb') as fp:
                        for chunk in resp.iter_content(chunk_size=chunk_size):
                            if not chunk:
                                continue
                            fp.write(chunk)
                            download_size += len(chunk)
                            
                            if total_size > 0:
                                percent = int(download_size / total_size * 100)
                                detail = f"{download_size/1024/1024:.1f}MB / {total_size/1024/1024:.1f}MB"
                                self.progress_sig.emit(percent, detail)
                            else:
                                detail = f"{download_size/1024/1024:.1f}MB / 大小未知"
                                self.progress_sig.emit(0, detail)
                    if download_size == 0:
                        raise ValueError('服务器返回空文件，请切换来源重试')
                    if total_size and download_size != total_size and not resp.headers.get('content-encoding'):
                        raise ValueError('文件未完整下载，请重试')
                    os.rename(partial_path, download_music_file_path)
                    partial_path = None
                    completed_path = download_music_file_path
                    if self.library_dir:
                        self.progress_sig.emit(100, '正在校验并保存曲库副本…')
                        library_path, created = archive_copy(completed_path, self.library_dir)
                        log_info(f'曲库副本{"已保存" if created else "已存在"}: {library_path}')
                    log_info(f'DownloadWorker 下载完成: {download_music_file_path}')
                    self.finished_sig.emit(True, '下载与曲库归档完成', download_music_file_path)
                else:
                    log_error(f'DownloadWorker 下载失败，状态码: {resp.status_code}')
                    self.finished_sig.emit(False, f"{self.song_info['song_name']}：服务器返回 {resp.status_code}，请尝试其他来源", "")
        except Exception as e:
            log_exception(f'DownloadWorker 执行出错: {str(e)}')
            if completed_path:
                self.finished_sig.emit(False, f'下载文件已保留：{completed_path}\n曲库副本未完成：{e}', completed_path)
            else:
                self.finished_sig.emit(False, f"{self.song_info.get('song_name', '歌曲')}：{str(e)}", "")
        finally:
            if partial_path and os.path.exists(partial_path):
                os.remove(partial_path)
