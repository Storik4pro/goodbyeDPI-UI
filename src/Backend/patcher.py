import os
import re
import shutil
import subprocess
import tempfile
import time
import traceback
from typing import Literal
from PySide6.QtCore import QObject, Slot, Signal, QThread
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtQml import QQmlApplicationEngine
import zipfile
import json
import requests
from packaging.version import Version

from _data import DEBUG, DEBUG_PATH, DIRECTORY, VERSION, settings
from logger import AppLogger
from utils import change_setting, download_update, get_download_url, get_latest_release

logger = AppLogger(VERSION, "patcher", DIRECTORY)

CDPIUI_UPDATE_FILENAME = "UpdateHelperFromGDPIUI.exe"
CDPIUI_UPDATE_URL = (
    "https://github.com/Storik4pro/GDPIUI-update-assistant/releases/latest/download/"
    + CDPIUI_UPDATE_FILENAME
)

class Patcher(QObject):
    errorHappens = Signal(str)
    downloadProgress = Signal(float)
    speedInfoChanged = Signal(str, str)
    downloadFinished = Signal(str)
    workFinished = Signal()
    patcherWorkFinished = Signal()
    preparationProgress = Signal()

    def __init__(self, stop_processes_for_migration):
        super().__init__()
        self.state = 'quit'
        self.qthread = None
        self._downloading_cdpiui = False
        self._stop_processes_for_migration = stop_processes_for_migration

    @Slot(result=bool)
    def download_update(self):
        return self._start_worker(PatchDownloadWorker())

    @Slot(result=bool)
    def download_cdpiui_update(self):
        return self._start_worker(PatchDownloadWorker(migrate_to_cdpiui=True))

    @Slot(result=bool)
    def is_downloading_cdpiui(self):
        return self._downloading_cdpiui

    @Slot(str, result=bool)
    def add_local_patch(self, file_path):
        return self._start_worker(PatchDownloadWorker(file_path))

    def _start_worker(self, worker):
        if self.qthread is not None:
            return False

        self.qthread = QThread()
        self.worker = worker
        self._downloading_cdpiui = worker.migrate_to_cdpiui
        worker.moveToThread(self.qthread)

        self.qthread.started.connect(worker.run)
        worker.progressChanged.connect(self.downloadProgress)
        worker.workFinished.connect(self.qthread.quit)
        worker.workFinished.connect(worker.deleteLater)
        self.qthread.finished.connect(self._worker_finished)
        self.qthread.finished.connect(self.qthread.deleteLater)

        if worker.local_file_path:
            worker.error.connect(self.errorHappens)
            worker.workFinished.connect(self.patcherWorkFinished)
        else:
            worker.progressChanged.connect(self.progressChanged)
            worker.speedInfoChanged.connect(self.speedInfoChanged)
            worker.downloadFinished.connect(self._download_finished)
            worker.error.connect(self.downloadFinished)
            worker.preparationProgress.connect(self.preparationProgress)
            worker.preparationProgress.connect(self.preparation)

        self.qthread.start()
        return True

    @Slot(str)
    def _download_finished(self, result):
        if self._downloading_cdpiui and result == 'True':
            try:
                self._stop_processes_for_migration()
            finally:
                # The assistant owns the update as soon as its process starts.
                os._exit(0)
            return
        self._downloading_cdpiui = False
        self.downloadFinished.emit(result)
        
    @Slot()
    def open_requirements(self):
        if os.path.exists(f'{DIRECTORY}unpacked_patch/requirements.json'):
            os.startfile(f'{DIRECTORY}unpacked_patch/requirements.json')
            
    @Slot()
    def get_ready_for_install(self):
        if os.path.exists(f'{DIRECTORY}unpacked_patch'):
            shutil.rmtree(f'{DIRECTORY}unpacked_patch')
    
    @Slot(float)
    def progressChanged(self, progress: float):
        self.state = 'progress'
        
    @Slot()
    def preparation(self):
        self.state = 'preparation'
        
    @Slot()
    def _worker_finished(self):
        self.state = 'quit'
        self.qthread = None
        self.worker = None
            
    @Slot(result=bool)
    def is_getting_ready(self):
        if self.state == 'preparation':
            return True
        else:
            return False

class PatchDownloadWorker(QObject):
    error = Signal(str)
    progressChanged = Signal(float)
    speedInfoChanged = Signal(str, str)
    downloadFinished = Signal(str)
    workFinished = Signal()
    preparationProgress = Signal()

    def __init__(self, local_file_path=None, *, migrate_to_cdpiui=False):
        super().__init__()
        self.local_file_path = local_file_path
        self.migrate_to_cdpiui = migrate_to_cdpiui
        self.processed_patches = []

    def run(self):
        if self.local_file_path:
            # Only for development mode. Unstable.
            time.sleep(2)
            success = self._process_patch(self.local_file_path, mode='manual')
            self.workFinished.emit()
            return 
        if self.migrate_to_cdpiui:
            success = self._download_and_launch_cdpiui_update()
        else:
            success = self._download_update()
        self.downloadFinished.emit(success)
        self.workFinished.emit()
        return

    def _download_and_launch_cdpiui_update(self):
        staging_directory = None
        launched = False
        try:
            staging_directory = tempfile.mkdtemp(prefix="cdpiui-update-")
            executable = os.path.join(staging_directory, CDPIUI_UPDATE_FILENAME)
            download_update(
                CDPIUI_UPDATE_URL,
                executable,
                self.progressChanged,
                speed_changed_signal=self.speedInfoChanged,
                debug_check=False,
                timeout=(10, 30),
            )
            with open(executable, "rb") as downloaded_file:
                if downloaded_file.read(2) != b"MZ":
                    return 'ERR_CDPIUI_INVALID_EXECUTABLE'

            application_directory = os.path.abspath(DIRECTORY or DEBUG_PATH)
            try:
                subprocess.Popen(
                    [executable, "--goodbyedpi-path", application_directory],
                    cwd=staging_directory,
                )
            except OSError as error:
                logger.create_error_log(f"Could not start the CDPIUI update assistant: {error}")
                return 'ERR_CDPIUI_LAUNCH'

            launched = True
            return 'True'
        except requests.HTTPError as error:
            return f'ERR_SERVER_STATUS_CODE_{error.response.status_code}'
        except (requests.RequestException, OSError, ValueError) as error:
            logger.create_error_log(f"Could not download the CDPIUI update assistant: {error}")
            return 'ERR_CDPIUI_DOWNLOAD'
        finally:
            if staging_directory and not launched:
                shutil.rmtree(staging_directory, ignore_errors=True)

    def _download_update(self):
        filename = 'patch.cdpipatch'
        directory = os.path.join((DEBUG_PATH if DEBUG else settings.settings['GLOBAL']['work_directory']), filename)
        self.local_file_path = directory
        try:
            url = get_download_url(
                get_latest_release(), 
                filetype='.cdpipatch', 
                debug_check=False
            )
        except KeyError:
            return 'ERR_INVALID_SERVER_RESPONSE'
        
        print(url)

        if "ERR" in url:
            self.progressChanged.emit(0.0)
            return url

        try:
            download_update(
                url, 
                directory, 
                self.progressChanged, 
                speed_changed_signal=self.speedInfoChanged,
                debug_check=False
            )
            self.progressChanged.emit(0.0)
            
            if DEBUG: 
                return 'ERR_DEBUG_MODE'
            
            change_setting('GLOBAL', 'after_update', "True")
            
            if os.path.isdir(f'{DIRECTORY}unpacked_patch'):
                shutil.rmtree(f'{DIRECTORY}unpacked_patch')
                
            os.makedirs(f'{DIRECTORY}unpacked_patch')
            
            return self._process_patch(directory)
        except requests.ConnectionError:
            return 'ERR_CONNECTION_LOST'
        except IOError as ex:
            logger.create_error_log(traceback.format_exc())
            return 'ERR_FILE_WRITE'
        except Exception as ex:
            return 'ERR_UNKNOWN'

    def _process_patch(self, patch_file, mode: Literal['manual', 'auto'] = 'auto'):
        self.preparationProgress.emit()
        
        if patch_file in self.processed_patches:
            print(f'Already processed - {patch_file}')
            return 'True'
        
        temp_dir = self._create_temp_dir(DEBUG_PATH+DIRECTORY)
        self.preparationProgress.emit()
        try:
            self._extract_patch(patch_file, temp_dir)
            
            if not patch_file.endswith('.cdpipatch'):
                self.processed_patches.append(temp_dir)
                return 'True'

            requirements_path = os.path.join(temp_dir, 'requirements.json')
            goodbyeDPI_UI_path = os.path.join(temp_dir, 'goodbyeDPI UI')
            
            self.preparationProgress.emit()
            
            if not os.path.exists(requirements_path) or not os.path.exists(goodbyeDPI_UI_path):
                shutil.rmtree(temp_dir)
                self.error.emit('ERR_INVALID_PATCH')
                return 'ERR_INVALID_PATCH'
            
            with open(requirements_path, 'r') as file:
                requirements = json.load(file)
            
            patch_urls = requirements.get('patch_urls', [])
            
            for url in patch_urls:
                self.preparationProgress.emit()
                match = re.search(r'/download/(\d+\.\d+\.\d+)/', url)
                if match and not DEBUG:
                    version = match.group(1)
                    if Version(version) <= Version(VERSION):
                        continue
                    
                dependency_patch_path = os.path.join(temp_dir, os.path.basename(url))
                try:
                    self._download_and_process_dependency(url, dependency_patch_path)
                except Exception as ex:
                    shutil.rmtree(temp_dir)
                    self.error.emit('ERR_PATCH_REQUIREMENTS_DOWNLOAD')
                    return 'ERR_PATCH_REQUIREMENTS_DOWNLOAD'
                
            self.processed_patches.append(temp_dir)
            
        except Exception as ex:
            shutil.rmtree(temp_dir)
            self.error.emit('ERR_INVALID_PATCH')
            return 'ERR_INVALID_PATCH'

        try:
            if self.local_file_path == patch_file:
                self._apply_patch(temp_dir)
                if mode == 'auto' and os.path.exists(self.local_file_path):
                    os.remove(self.local_file_path)
                    
        except Exception as ex:
            print(ex)
            
            for i, patch_url in enumerate(self.processed_patches):
                shutil.rmtree(self.processed_patches[i])
            self.processed_patches.clear()
            
            shutil.rmtree(f'{DIRECTORY}unpacked_patch')
            
            self.error.emit('ERR_PATCH_APPLY')
            return 'ERR_PATCH_APPLY'
        
        return 'True'
    
    def _download_and_process_dependency(self, url, dependency_patch_path):
        download_update(url, dependency_patch_path, self.progressChanged, debug_check=False)

        self._process_patch(dependency_patch_path)
            

    def _apply_patch(self, patch_dir):
        self.preparationProgress.emit()
        
        goodbyeDPI_UI_path = f'{DIRECTORY}unpacked_patch/goodbyeDPI UI'
        changed_files = []
        
        for i, patch_url in enumerate(self.processed_patches):
            if not os.path.exists(os.path.join(DEBUG_PATH+DIRECTORY, patch_url, "goodbyeDPI UI")):
                shutil.move(patch_url, goodbyeDPI_UI_path)
            else:
                _tmp = os.path.join(DEBUG_PATH+DIRECTORY, patch_url, "goodbyeDPI UI")
                for root, _, files in os.walk(_tmp):
                    relative_path = os.path.relpath(root, _tmp)
                    target_dir = os.path.join(goodbyeDPI_UI_path, relative_path)
                    
                    if not os.path.exists(target_dir):
                        os.makedirs(target_dir)
                    for file in files:
                        shutil.move(os.path.join(root, file), os.path.join(target_dir, file))
                        
        old_directory = os.path.join(DIRECTORY, '.old')
        if os.path.exists(old_directory):
            shutil.rmtree(old_directory)
            
        os.makedirs(old_directory)
        
        for root, _, files in os.walk(goodbyeDPI_UI_path):
            for file in files:
                source_path = os.path.relpath(os.path.join(root, file), goodbyeDPI_UI_path)
                target_path = os.path.join(old_directory, os.path.relpath(root, goodbyeDPI_UI_path), 
                                           file)
                
                _file = os.path.join(DEBUG_PATH+DIRECTORY, source_path)
                if os.path.exists(_file) and source_path != ".":
                    if not os.path.isfile(_file) and not os.path.exists(target_path):
                        os.makedirs(target_path)
                        continue
                
                    if not os.path.exists(target_path):
                        target_dir = os.path.dirname(target_path)
                        if not os.path.exists(target_dir):
                            os.makedirs(target_dir)
                        
                    shutil.copy(os.path.join(DEBUG_PATH+DIRECTORY, source_path), target_path)

        zip_file_path = os.path.join(patch_dir, '..', '_portable.zip')
        if os.path.exists(zip_file_path):
            os.remove(zip_file_path)

        self.preparationProgress.emit()
        shutil.make_archive(zip_file_path.replace('.zip', ''), 'zip', f'{DIRECTORY}unpacked_patch')
        try:
            for i, patch_url in enumerate(self.processed_patches):
                shutil.rmtree(self.processed_patches[i])
        except Exception as ex:
            logger.create_error_log(traceback.format_exc())
        self.processed_patches.clear()
        
        shutil.rmtree(f'{DIRECTORY}unpacked_patch')
        
        
    def _extract_patch(self, patch_file, destination):
        with zipfile.ZipFile(patch_file, 'r') as zip_ref:
            total_files = len(zip_ref.infolist())
            for i, file in enumerate(zip_ref.infolist(), 1):
                zip_ref.extract(file, destination)
                self.progressChanged.emit(i / total_files * 100)
        
    def _create_temp_dir(self, base_dir):
        return tempfile.mkdtemp(dir=base_dir)    
     
