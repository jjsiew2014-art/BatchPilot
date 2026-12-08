"""Safe BatchPilot review probes: fake page objects and a temporary Core DB.
No browser, GUI, login, real channel, or real upload is used.
Usage: repository-venv-python review_probes.py REPOSITORY_ROOT
"""
from __future__ import annotations
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch
ROOT = Path(sys.argv[1]).resolve()
sys.path[:0] = [str(ROOT / 'workers/python/src'), str(ROOT / 'apps/desktop')]
from ytbs_workers.youtube_studio.services.verification_service import UploadVerificationService
from ytbs_workers.youtube_studio.services.subtitle_validator import validate_subtitle_file
from ytbs_workers.browser.resource_manager import BrowserResourceManager
from services.core_client import CoreClient

def result(name, **details):
    print(json.dumps({'probe': name, **details}, ensure_ascii=False), flush=True)

async def verify_case(name, rows, **overrides):
    content = type('FakeContent', (), {})()
    content.list_recent_videos = AsyncMock(return_value=rows)
    confirmation = type('FakeConfirmation', (), {})()
    confirmation.read_confirmation = AsyncMock(return_value={'visible': False})
    page = type('FakePage', (), {})()
    options = dict(channel_id='local_channel', studio_url='', expected_title='Expected title',
                   expected_visibility='private', known_video_id='EXPECTED_ID',
                   file_upload_completed=True, metadata_confirmed=True,
                   thumbnail_required=False, thumbnail_uploaded=False)
    options.update(overrides)
    with patch('ytbs_workers.youtube_studio.services.verification_service.ContentPage', return_value=content), \
         patch('ytbs_workers.youtube_studio.services.verification_service.ConfirmationDialogComponent', return_value=confirmation):
        res = await UploadVerificationService().verify_upload(page, **options)
    result(name, observed=res.model_dump())

class FakeBrowserManager:
    def active_sessions(self): return []
    def is_channel_open(self, channel): return False

async def python_probes():
    await verify_case('known_video_id_accepts_wrong_row',
                     [{'video_id': 'WRONG_ID', 'title': 'Expected title', 'visibility': 'private'}])
    await verify_case('wrong_scheduled_time_accepted',
                     [{'video_id':'EXPECTED_ID', 'title':'Expected title', 'visibility':'scheduled',
                       'schedule_text':'January 1, 2027, 01:00'}],
                     expected_visibility='scheduled', expected_schedule_date='2030-01-02')
    await verify_case('closed_dialog_without_remote_readback_verified', [],
                     expected_visibility='scheduled', expected_schedule_date='2030-01-02',
                     publish_submitted_and_closed=True)
    a, b = BrowserResourceManager(FakeBrowserManager()), BrowserResourceManager(FakeBrowserManager())
    entered = 0
    both_ready = asyncio.Event()
    async def hold(manager, channel):
        nonlocal entered
        async with manager.acquire_upload_slot(channel, profile_dir=str(ROOT / 'fake-shared-profile')):
            entered += 1
            if entered == 2: both_ready.set()
            await asyncio.wait_for(both_ready.wait(), timeout=1)
    await asyncio.gather(hold(a, 'A'), hold(b, 'B'))
    result('separate_resource_managers_allow_same_profile', simultaneous_holders=entered)
    manager = BrowserResourceManager(FakeBrowserManager(), max_concurrent_uploads=1)
    async with manager.acquire_upload_slot('A'):
        manager.configure_limits(max_concurrent_uploads=1)
        async with manager.acquire_upload_slot('B'):
            result('semaphore_replacement_breaks_concurrency_limit', observed=manager.get_status().model_dump())
    with tempfile.TemporaryDirectory(prefix='batchpilot-review-srt-') as d:
        p = Path(d) / 'invalid.en.srt'
        p.write_text('1\n00:99:99,000 --> 00:00:01,000\nImpossible range\n', encoding='utf-8')
        val = validate_subtitle_file(p)
        result('invalid_srt_timing_accepted', valid=val.is_valid, cue_count=val.cue_count)

def core_probes():
    with tempfile.TemporaryDirectory(prefix='batchpilot-review-core-') as d:
        base = Path(d)
        binary = ROOT / 'core/rust/target/debug' / ('ytbs-core.exe' if sys.platform == 'win32' else 'ytbs-core')
        core = CoreClient(core_binary=binary, data_dir=base / 'appdata')
        core.start()
        try:
            ch = core.call('CREATE_CHANNEL', {'name':'Isolated review channel', 'url':'https://youtube.com/channel/UC_LOCAL_REVIEW',
                            'is_enabled':True, 'profile_dir':str(base / 'profile')})
            core.call('UPSERT_CHANNEL_UPLOAD_SETTINGS', {'channel_id':ch['id'], 'thumbnail_policy':'optional',
                       'expected_youtube_channel_id':'UC_LOCAL_REVIEW', 'confirmation_mode':'manual_confirmation'})
            core.call('UPDATE_BROWSER_PROFILE_AUTH', {'channel_id':ch['id'], 'auth_status':'authenticated',
                       'verified_channel_id':'UC_LOCAL_REVIEW'})
            def submit(key, subtitle=False):
                v = base / f'{key}.mp4'; v.write_bytes(('ISOLATED_FAKE_VIDEO_' + key).encode())
                payload = {'item_key':key, 'video_path':str(v), 'title':'Isolated review title', 'description':'desc',
                           'description_source':'custom', 'visibility':'private'}
                if subtitle:
                    s = base / f'{key}.en.srt'
                    s.write_text('1\n00:00:00,000 --> 00:00:01,000\nHello\n', encoding='utf-8')
                    payload.update(subtitle_enabled=True, subtitle_path=str(s), subtitle_language='en')
                res = core.call('SUBMIT_QUICK_UPLOAD_BATCH', {'quick_batch_id':key,'channel_id':ch['id'],'items':[payload]})
                return res['tasks'][0]['id']
            def advance(t):
                for stage in ['preparing','browser_starting','authenticating','uploading','processing','details_saving','visibility_configuring','verifying']:
                    core.call('UPDATE_UPLOAD_STAGE', {'task_id':t,'stage':stage})
            def task(t): return core.call('GET_UPLOAD_STATUS', {'task_id':t})['task']
            tid = submit('subtitle_probe', subtitle=True)
            result('quick_upload_overrides_manual_confirmation', configured='manual_confirmation', observed=task(tid)['confirmation_mode'])
            advance(tid)
            core.call('RECORD_UPLOAD_VERIFICATION', {'task_id':tid,'observed_video_id':'ISOLATED_ID',
                      'file_upload_verified':True,'video_record_verified':True,'metadata_verified':True,
                      'thumbnail_verified':True,'visibility_verified':True,'schedule_verified':True,
                      'subtitle_verified':False,'overall_status':'verified'})
            t = task(tid)
            result('enabled_unverified_subtitle_does_not_block_completion', stage=t['upload_stage'],
                   subtitle_enabled=t['subtitle_enabled'], subtitle_verified=t['subtitle_verified'])
            retry = core.call('RETRY_UPLOAD_TASK', {'task_id':tid, 'remote_check_confirmed':True})
            result('completed_task_retry_retains_verification', stage=retry['upload_stage'],verification=retry['verification_status'])
            tid = submit('false_axes_probe'); advance(tid)
            core.call('RECORD_UPLOAD_VERIFICATION', {'task_id':tid,'overall_status':'verified'})
            result('false_verification_axes_still_complete', stage=task(tid)['upload_stage'])
            tid = submit('invalid_stage_probe')
            try:
                core.call('RECORD_UPLOAD_VERIFICATION', {'task_id':tid,'overall_status':'verified'})
            except Exception as exc:
                t = task(tid)
                result('failed_verification_transition_partially_commits', error=str(exc),
                       stage=t['upload_stage'],verification=t['verification_status'])
            # Reuse a registered path after its bytes have changed.
            original = base / 'invalid_stage_probe.mp4'
            original.write_bytes(b'REPLACED_MEDIA_WITH_DIFFERENT_SIZE')
            res = core.call('SUBMIT_QUICK_UPLOAD_BATCH', {'quick_batch_id':'changed_file','channel_id':ch['id'],
                       'items':[{'item_key':'changed','video_path':str(original),'title':'Changed','description':'desc',
                                 'description_source':'custom','visibility':'private','allow_reupload':True}]})
            stale = res['tasks'][0]
            result('same_path_replaced_file_uses_stale_metadata', recorded_size=stale['video_file_size'], actual_size=original.stat().st_size)
            first = base / 'partial_batch_first.mp4'; first.write_bytes(b'ISOLATED_LONG_ENOUGH_MEDIA')
            second = base / 'partial_batch_second.mp4'; second.write_bytes(b'ISOLATED_DIFFERENT_VIDEO')
            items = [{'item_key':'partial_first','video_path':str(first),'title':'first','description':'desc','visibility':'private'},
                     {'item_key':'partial_second','video_path':str(second),'title':'second','description':'desc','visibility':'INVALID'}]
            try:
                out = core.call('SUBMIT_QUICK_UPLOAD_BATCH', {'quick_batch_id':'partial_batch','channel_id':ch['id'],'items':items})
                result('batch_second_item_error', returned=out)
            except Exception as exc:
                queue = core.call('GET_UPLOAD_QUEUE', {})
                persisted = [t for t in queue['tasks'] if t.get('quick_batch_id') == 'partial_batch']
                result('batch_error_leaves_first_item_committed', error=str(exc),persisted_count=len(persisted))
        finally:
            core.stop()

if __name__ == '__main__':
    asyncio.run(python_probes())
    core_probes()
    print('REVIEW_PROBES_COMPLETED', flush=True)
