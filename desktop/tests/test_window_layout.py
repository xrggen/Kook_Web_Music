import unittest
from types import SimpleNamespace
from desktop.window_layout import attach_window_fit,fit_zoom


class Event:
    def __init__(self):self.handlers=[]
    def __iadd__(self,fn):self.handlers.append(fn);return self
    def __isub__(self,fn):self.handlers.remove(fn);return self
    def fire(self):
        for fn in self.handlers[:]:fn(None,None)


class FitTests(unittest.TestCase):
    def test_fit_follows_window_size_without_enlarging_large_windows(self):
        for width,height,expected in [(1280,820,1),(1200,800,1),(1040,640,.8),(1600,640,.8),(1920,1080,1),(200,100,.75)]:
            self.assertEqual(fit_zoom(width,height),expected)

    def test_dpi_does_not_apply_the_display_scale_twice(self):
        self.assertEqual(fit_zoom(1560,960,144),.8)
        self.assertEqual(fit_zoom(2080,1280,192),.8)
        for bad in [(0,640,96),(1040,0,96),(1040,640,0),('x',640,96),(float('inf'),640,96)]:
            self.assertIsNone(fit_zoom(*bad))

    def test_native_resize_restore_dpi_and_close_have_one_owner(self):
        core=SimpleNamespace(Settings=SimpleNamespace(IsZoomControlEnabled=True))
        view=SimpleNamespace(ClientSize=SimpleNamespace(Width=1040,Height=640),DeviceDpi=96,IsDisposed=False,
            ZoomFactor=1.,CoreWebView2=core,SizeChanged=Event(),CoreWebView2InitializationCompleted=Event())
        form=SimpleNamespace(webview=view,DpiChanged=Event(),FormClosed=Event())
        window=SimpleNamespace(native=form)
        fit=attach_window_fit(window)
        self.assertEqual(view.ZoomFactor,.8);self.assertFalse(core.Settings.IsZoomControlEnabled)
        self.assertIs(attach_window_fit(window),fit);self.assertEqual(len(view.SizeChanged.handlers),1)
        view.ClientSize.Width=1920;view.ClientSize.Height=1080;view.SizeChanged.fire()
        self.assertEqual(view.ZoomFactor,1)
        view.ClientSize.Width=1560;view.ClientSize.Height=960;view.DeviceDpi=144;form.DpiChanged.fire()
        self.assertEqual(view.ZoomFactor,.8)
        view.ClientSize.Height=0;view.SizeChanged.fire();self.assertEqual(view.ZoomFactor,.8)
        form.FormClosed.fire();self.assertFalse(view.SizeChanged.handlers);self.assertFalse(form.DpiChanged.handlers)

    def test_waits_for_core_initialization(self):
        view=SimpleNamespace(ClientSize=SimpleNamespace(Width=1040,Height=640),DeviceDpi=96,IsDisposed=False,
            ZoomFactor=1.,CoreWebView2=None,SizeChanged=Event(),CoreWebView2InitializationCompleted=Event())
        form=SimpleNamespace(webview=view,FormClosed=Event())
        fit=attach_window_fit(SimpleNamespace(native=form));self.assertEqual(view.ZoomFactor,1)
        view.CoreWebView2=SimpleNamespace(Settings=SimpleNamespace(IsZoomControlEnabled=True))
        view.CoreWebView2InitializationCompleted.fire();self.assertEqual(view.ZoomFactor,.8);fit.close()


if __name__=='__main__':unittest.main()
