"""Offline fixtures exercise real files/state, never install or execute a binary."""
import hashlib
import os
import threading
import unittest
import uuid
from dataclasses import replace
from pathlib import Path

from desktop.update_controller import UpdateController
from desktop.update_core import Candidate, Identity, UpdateEngine, VerifiedDecision, version_key
from desktop.update_state import UpdateFailure, UpdateStore, exclusive_lock


TEST_ROOT = (Path(r'C:\Users\Administrator\Desktop\VibeCoding\env\codex_temp-script') if os.name == 'nt'
             else Path(__import__('tempfile').gettempdir())) / 'kookmusic-v3-ota-tests-20261202'


class OfflineProvider:
    def __init__(self, candidate):
        self.candidate, self.requests = candidate, []
        self.revision, self.epoch, self.transform = 1, 0, lambda decision: decision
        self.body, self.on_chunk = [b'ab', b'cd'], lambda: None

    def check(self, request):
        self.requests.append(request)
        return self.transform(VerifiedDecision(request, 'update-available' if self.candidate else 'up-to-date',
                                              self.candidate, self.revision, self.epoch, 990, 1100))

    def chunks(self, candidate, cancelled):
        for chunk in self.body:
            self.on_chunk()
            yield chunk


class OfflineInstaller:
    def __init__(self): self.calls = 0; self.health = True
    def can_install(self, current, candidate): return True
    def execute(self, path, candidate, transaction): self.calls += 1
    def healthy(self, current): return self.health


class LocalUpdateTests(unittest.TestCase):
    def setUp(self):
        self.root = TEST_ROOT / uuid.uuid4().hex
        self.current = Identity('Kook_Web_Music', 'app', 'main', 'windows-x64-test', 'test.desktop', 'per-user', '1.0.0')
        self.target = replace(self.current, version='1.1.0', release_id=str(uuid.uuid4()))
        self.candidate = Candidate(self.target, 'stable', hashlib.sha256(b'abcd').hexdigest(), 4, 'a'*64, '1.0.0', 2)
        self.provider, self.installer = OfflineProvider(self.candidate), OfflineInstaller()
        self.store = UpdateStore(self.root, 'test-only-product')
        self.engine = UpdateEngine(self.current, self.store, self.provider, self.installer, clock=lambda: 1000)
        self.store = self.engine.store

    def assertCode(self, code, action):
        with self.assertRaises(UpdateFailure) as raised: action()
        self.assertEqual(code, raised.exception.code)

    def ready(self):
        self.engine.check()
        self.engine.download(self.engine.handle)
        self.assertEqual('ready', self.engine.state)

    def test_full_transaction_requires_restart_identity_and_health_confirmation(self):
        self.ready()
        self.engine.install(self.engine.handle, True)
        self.assertEqual('awaiting-restart', self.engine.state)
        self.assertEqual(1, self.installer.calls)
        self.assertEqual('install', self.provider.requests[-1].intent)
        self.assertNotEqual(self.provider.requests[0].nonce, self.provider.requests[1].nonce)
        self.assertEqual(self.target.release_id, self.provider.requests[-1].requested_release_id)
        self.assertEqual(0, self.store.load()['security_epoch'])
        next_engine = UpdateEngine(self.target, self.store, self.provider, self.installer, clock=lambda: 1000)
        next_engine.reconcile()
        self.assertEqual('confirmed', next_engine.state)
        self.assertEqual(2, self.store.load()['security_epoch'])

    def test_user_confirmation_is_required_and_does_not_discard_ready_package(self):
        self.ready()
        self.assertCode('OTA_CONFIRMATION_REQUIRED', lambda: self.engine.install(self.engine.handle, False))
        self.assertEqual('ready', self.engine.state)
        self.assertEqual(0, self.installer.calls)

    def test_changed_candidate_cannot_replace_downloaded_release_at_install(self):
        self.ready()
        self.provider.candidate = replace(self.candidate, identity=replace(self.target, version='1.2.0'))
        self.assertCode('OTA_CANDIDATE_CHANGED', lambda: self.engine.install(self.engine.handle, True))
        self.assertEqual(0, self.installer.calls)

    def test_tampering_after_download_is_detected_before_installer(self):
        self.ready()
        self.store.path(self.engine.package).write_bytes(b'bad!')
        self.assertCode('OTA_HASH_MISMATCH', lambda: self.engine.install(self.engine.handle, True))
        self.assertEqual(0, self.installer.calls)

    def test_corrupt_or_oversized_stream_never_becomes_ready(self):
        for body, code in [([b'bad!'], 'OTA_HASH_MISMATCH'), ([b'abcde'], 'OTA_SIZE_MISMATCH')]:
            self.provider.body = body
            self.engine.check()
            self.assertCode(code, lambda: self.engine.download(self.engine.handle))
            self.assertNotEqual('ready', self.engine.state)

    def test_cancel_returns_to_available_and_does_not_install_partial(self):
        self.engine.check()
        self.provider.on_chunk = self.engine.cancel
        self.engine.download(self.engine.handle)
        self.assertEqual('available', self.engine.state)
        self.assertIsNone(self.engine.package)
        self.assertEqual('OTA_CANCELLED', self.engine.code)

    def test_parallel_check_and_subscription_do_not_replace_inflight_request(self):
        entered, release = threading.Event(), threading.Event()
        def blocking(decision): entered.set(); release.wait(5); return decision
        self.provider.transform = blocking
        thread = threading.Thread(target=self.engine.check)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assertCode('OTA_BUSY', self.engine.check)
            self.assertCode('OTA_BUSY', lambda: self.engine.subscription('beta', True))
        finally:
            release.set(); thread.join(5)
        self.assertEqual('available', self.engine.state)

    def test_nonce_context_expiry_and_revision_are_independently_checked(self):
        cases = [
            ('OTA_TRUST_ERROR', lambda d: replace(d, request=replace(d.request, nonce='0'*32))),
            ('OTA_DECISION_EXPIRED', lambda d: replace(d, expires_at=999)),
            ('OTA_TRUST_ERROR', lambda d: replace(d, catalog_revision=True)),
            ('OTA_IDENTITY_MISMATCH', lambda d: replace(d, candidate=replace(self.candidate, identity=replace(self.target, project='gen_ScreenShare')))),
        ]
        for code, transform in cases:
            self.provider.transform = transform
            self.assertCode(code, self.engine.check)
        self.assertEqual(0, self.store.load()['catalog_revision'])

    def test_catalog_and_security_floors_cannot_regress_across_restart(self):
        self.provider.revision, self.provider.epoch = 5, 1
        self.engine.check()
        other = UpdateEngine(self.current, self.store, self.provider, self.installer, clock=lambda: 1000)
        self.provider.revision = 4
        self.assertCode('OTA_CATALOG_ROLLBACK', other.check)
        self.provider.revision, self.provider.epoch = 6, 0
        self.assertCode('OTA_SECURITY_ROLLBACK', other.check)
        self.assertEqual(5, self.store.load()['catalog_revision'])

    def test_store_writes_cannot_overwrite_newer_floor_or_pending_transaction(self):
        stale = self.store.load()
        self.engine.check()
        self.assertCode('OTA_CATALOG_ROLLBACK', lambda: self.store.save(stale))
        self.engine.download(self.engine.handle); self.engine.install(self.engine.handle, True)
        stale = {**self.store.load(), 'journal': None}
        self.assertCode('OTA_STATE_CHANGED', lambda: self.store.save(stale))

    def test_corrupt_state_is_not_silently_reset(self):
        self.store.prepare(); self.store.path('state.json').write_text('{"schema":1,"schema":1}')
        self.assertCode('OTA_STATE_INVALID', self.store.load)
        controller = UpdateController(store=self.store)
        self.assertEqual('recovery-required', controller.get_snapshot()['state'])
        self.assertEqual('OTA_STATE_INVALID', controller.invoke('check')['code'])

    def test_subscription_persists_but_cannot_enable_a_source(self):
        controller = UpdateController(store=self.store)
        self.assertTrue(controller.invoke('subscription', {'channel':'beta', 'opt_in':True})['ok'])
        next_controller = UpdateController(store=self.store)
        self.assertTrue(next_controller.get_snapshot()['prerelease_opt_in'])
        self.assertEqual('OTA_NOT_CONFIGURED', next_controller.invoke('check')['code'])
        self.assertEqual('OTA_INVALID_REQUEST', controller.invoke('subscription', {'channel':'beta','opt_in':False})['code'])

    def test_semver_policy_has_numeric_beta_order_and_never_remaps_alpha(self):
        self.assertGreater(version_key('1.0.0-beta.10'), version_key('1.0.0-beta.2'))
        self.assertGreater(version_key('1.0.0'), version_key('1.0.0-beta.999'))
        for value in ['v1.0.0', '1.0.0-alpha1.9', '1.0.0-beta.01', '01.0.0', '1.0.0+build']:
            self.assertCode('OTA_VERSION_UNSUPPORTED', lambda: version_key(value))

    def test_beta_to_stable_requires_explicit_ga_promotion(self):
        beta = replace(self.current, version='1.1.0-beta.7', stage='beta', release_id=str(uuid.uuid4()))
        engine = UpdateEngine(beta, self.store, self.provider, self.installer, clock=lambda:1000)
        engine.subscription('beta', True)
        self.assertCode('OTA_GA_REQUIRED', engine.check)
        ga = replace(beta, stage='ga', promotion_target='1.1.0')
        self.provider.candidate = replace(self.candidate, promotes_from=(ga.release_id,))
        engine = UpdateEngine(ga, self.store, self.provider, self.installer, clock=lambda:1000)
        engine.check()
        self.assertEqual('available', engine.state)

    def test_wrong_new_binary_or_failed_health_requires_recovery(self):
        self.ready(); self.engine.install(self.engine.handle, True)
        old = UpdateEngine(self.current, self.store, self.provider, self.installer, clock=lambda:1000)
        self.assertCode('OTA_RECOVERY_REQUIRED', old.reconcile)
        self.installer.health = False
        new = UpdateEngine(self.target, self.store, self.provider, self.installer, clock=lambda:1000)
        self.assertCode('OTA_RECOVERY_REQUIRED', new.reconcile)
        self.assertEqual('awaiting-restart', self.store.load()['journal']['stage'])

    def test_path_injection_and_install_lock_are_rejected(self):
        self.assertCode('OTA_STORAGE_ERROR', lambda:self.store.path('../outside.pkg'))
        self.ready()
        with exclusive_lock(self.store.path('install.lock'), 'TEST_LOCK'):
            self.assertCode('OTA_INSTALL_LOCKED', lambda:self.engine.install(self.engine.handle, True))
        self.assertEqual(0, self.installer.calls)

    def test_withdrawn_release_cannot_execute_previously_downloaded_package(self):
        self.ready()
        def revoked(_): raise UpdateFailure('OTA_RELEASE_REVOKED')
        self.provider.transform = revoked
        self.assertCode('OTA_RELEASE_REVOKED', lambda:self.engine.install(self.engine.handle, True))
        self.assertEqual(0, self.installer.calls)

    def test_project_component_and_target_do_not_share_state_or_cache(self):
        self.engine.check()
        for identity in [replace(self.current, project='another-project'), replace(self.current, component='cloud'), replace(self.current, target='other-target')]:
            other = UpdateEngine(identity, self.store, self.provider, clock=lambda:1000)
            self.assertNotEqual(self.store.root, other.store.root)
            self.assertEqual(0, other.data['catalog_revision'])

    def test_changed_subscription_invalidates_old_candidate_handle(self):
        self.engine.check(); handle = self.engine.handle
        self.engine.subscription('beta', True)
        self.assertCode('OTA_INVALID_REQUEST', lambda:self.engine.download(handle))

    def test_no_update_and_download_deadline_are_explicit_states(self):
        self.provider.candidate = None
        self.engine.check()
        self.assertEqual('up-to-date', self.engine.state)
        self.provider.candidate = self.candidate
        self.engine.check()
        values = iter([0, 1801])
        self.engine.monotonic = lambda:next(values)
        self.assertCode('OTA_DOWNLOAD_TIMEOUT', lambda:self.engine.download(self.engine.handle))


if __name__ == '__main__': unittest.main()
