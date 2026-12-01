import sys
import unittest
from pathlib import Path
from unittest import mock

PLATFORM_DIR = Path(__file__).resolve().parents[1]
if str(PLATFORM_DIR) not in sys.path:
    sys.path.insert(0, str(PLATFORM_DIR))
import bili_utils


class BiliSearchTests(unittest.TestCase):
    def test_exact_bv_uses_details_without_the_keyword_index(self):
        info = {'title': 'Video', 'author': 'Author', 'cover': 'https://i0.hdslb.com/cover.jpg'}
        with mock.patch.object(bili_utils, 'get_bili_video_info', return_value=info) as details, mock.patch.object(bili_utils, '_get_session') as session:
            rows = bili_utils.search_bili_music('  bv1ob411377C  ')
        details.assert_called_once_with('BV1ob411377C')
        session.assert_not_called()
        self.assertEqual('BV1ob411377C', rows[0]['id'])
        self.assertEqual('Video', rows[0]['name'])
        self.assertEqual([{'name': 'Author'}], rows[0]['ar'])

    def test_missing_video_does_not_fall_back_to_unrelated_keyword_results(self):
        with mock.patch.object(bili_utils, 'get_bili_video_info', return_value=None), mock.patch.object(bili_utils, '_get_session') as session:
            self.assertEqual([], bili_utils.search_bili_music('BV1ob411377C'))
        session.assert_not_called()

    def test_invalid_bounds_and_later_pages_do_not_query_details(self):
        with mock.patch.object(bili_utils, 'get_bili_video_info') as details:
            self.assertEqual([], bili_utils.search_bili_music('BV1ob411377C', limit=0))
            self.assertEqual([], bili_utils.search_bili_music('BV1ob411377C', page=2))
        details.assert_not_called()

    def test_normal_keywords_keep_the_keyword_search_path(self):
        with mock.patch.object(bili_utils, '_get_session') as session, mock.patch.object(bili_utils, '_bili_headers', return_value={}), mock.patch.object(bili_utils, 'get_bili_video_info') as details:
            session.return_value.get.return_value.json.return_value = {'code': 0, 'data': {'result': []}}
            self.assertEqual([], bili_utils.search_bili_music('music'))
        details.assert_not_called()
        self.assertEqual('music', session.return_value.get.call_args.kwargs['params']['keyword'])
