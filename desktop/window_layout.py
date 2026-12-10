"""DPI-aware native WebView2 fit, independent of page zoom and DOM measurements."""
from math import isfinite


def fit_zoom(width, height, dpi=96):
    """Keep an effective 1200 x 800 canvas, with readable 75–100% UI density."""
    try:
        width,height,dpi=map(float,(width,height,dpi))
        if not all(isfinite(v) and v>0 for v in (width,height,dpi)):return None
    except (ValueError,TypeError):return None
    density=dpi/96
    return round(max(.75,min(1.,width/density/1200,height/density/800)),3)


class WindowFit:
    def __init__(self,form):
        self.form,self.view=form,form.webview
        self.closed=False
        self.handler=self.update
        self.close_handler=self.close
        self.view.SizeChanged+=self.handler
        self.view.CoreWebView2InitializationCompleted+=self.handler
        self.dpi_event=hasattr(form,'DpiChanged')
        if self.dpi_event:form.DpiChanged+=self.handler
        form.FormClosed+=self.close_handler
        self.update()

    def update(self,*_):
        if self.closed or self.view.IsDisposed:return
        factor=fit_zoom(self.view.ClientSize.Width,self.view.ClientSize.Height,self.view.DeviceDpi)
        if factor is None:return  # Minimize/initialization can temporarily have zero size.
        core=self.view.CoreWebView2
        if core is None:return
        core.Settings.IsZoomControlEnabled=False
        # Native zoom keeps CSS viewport coordinates and dropdown hit targets aligned.
        # Never derive this from innerWidth/devicePixelRatio: those change with zoom.
        if abs(float(self.view.ZoomFactor)-factor)>=.005:self.view.ZoomFactor=factor

    def close(self,*_):
        if self.closed:return
        self.closed=True
        self.view.SizeChanged-=self.handler
        self.view.CoreWebView2InitializationCompleted-=self.handler
        if self.dpi_event:self.form.DpiChanged-=self.handler
        self.form.FormClosed-=self.close_handler


def attach_window_fit(window):
    form=window.native
    if not getattr(form,'_kook_window_fit',None):form._kook_window_fit=WindowFit(form)
    return form._kook_window_fit
