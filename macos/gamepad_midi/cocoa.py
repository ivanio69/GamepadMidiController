"""Small typed Objective-C bridge for AppKit/WebKit. Uses Apple's system frameworks."""
import ctypes as C
import json
from pathlib import Path

P = C.c_void_p
class Point(C.Structure): _fields_ = [('x', C.c_double), ('y', C.c_double)]
class Size(C.Structure): _fields_ = [('width', C.c_double), ('height', C.c_double)]
class Rect(C.Structure): _fields_ = [('origin', Point), ('size', Size)]

def rect(x,y,w,h): return Rect(Point(x,y), Size(w,h))

objc = C.CDLL('/usr/lib/libobjc.A.dylib')
for framework in ('AppKit', 'WebKit'):
    C.CDLL(f'/System/Library/Frameworks/{framework}.framework/{framework}', mode=C.RTLD_GLOBAL)
objc.objc_getClass.argtypes=[C.c_char_p]; objc.objc_getClass.restype=P
objc.sel_registerName.argtypes=[C.c_char_p]; objc.sel_registerName.restype=P
objc.objc_allocateClassPair.argtypes=[P,C.c_char_p,C.c_size_t]; objc.objc_allocateClassPair.restype=P
objc.objc_registerClassPair.argtypes=[P]
objc.class_addMethod.argtypes=[P,P,P,C.c_char_p]; objc.class_addMethod.restype=C.c_bool
_msg = C.cast(objc.objc_msgSend, P).value
_cache = {}

def cls(name): return objc.objc_getClass(name.encode())
def sel(name): return objc.sel_registerName(name.encode())
def send(target, selector, *args, restype=P, argtypes=None):
    if argtypes is None:
        argtypes = [P if v is None or isinstance(v,int) else C.c_double if isinstance(v,float) else type(v) for v in args]
    key = (restype, tuple(argtypes))
    if key not in _cache: _cache[key]=C.CFUNCTYPE(restype,P,P,*argtypes)(_msg)
    return _cache[key](target,sel(selector),*args)

def ns(value):
    return send(cls('NSString'),'stringWithUTF8String:',value.encode('utf-8'),argtypes=[C.c_char_p])
def string(value):
    if not value: return ''
    raw=send(value,'UTF8String',restype=C.c_char_p)
    return raw.decode('utf-8','replace') if raw else ''
def new(name): return send(send(cls(name),'alloc'),'init')

class Window:
    def __init__(self, html, on_action, on_tick, on_close):
        self.on_action=on_action; self.on_tick=on_tick; self.on_close=on_close
        self.callbacks=[]; self.ready=False; self.quitting=False; self.last_state=None
        self.pool=new('NSAutoreleasePool')
        self.app=send(cls('NSApplication'),'sharedApplication')
        send(self.app,'setActivationPolicy:',0,argtypes=[C.c_long])
        delegate_cls=objc.objc_allocateClassPair(cls('NSObject'),b'GPMAppDelegate',0)
        self.add(delegate_cls,'tick:',None,[P],self.tick,b'v@:@')
        self.add(delegate_cls,'userContentController:didReceiveScriptMessage:',None,[P,P],self.message,b'v@:@@')
        self.add(delegate_cls,'applicationShouldTerminate:',C.c_ulong,[P],self.terminate,b'Q@:@')
        self.add(delegate_cls,'windowShouldClose:',C.c_bool,[P],self.close_window,b'B@:@')
        self.add(delegate_cls,'quit:',None,[P],lambda *_:send(self.app,'terminate:',None),b'v@:@')
        objc.objc_registerClassPair(delegate_cls)
        self.delegate=send(send(delegate_cls,'alloc'),'init')
        send(self.app,'setDelegate:',self.delegate)
        menu=new('NSMenu'); root=new('NSMenuItem'); appmenu=new('NSMenu')
        quititem=send(send(cls('NSMenuItem'),'alloc'),'initWithTitle:action:keyEquivalent:',ns('Quit Gamepad MIDI'),sel('quit:'),ns('q'))
        send(quititem,'setTarget:',self.delegate)
        send(appmenu,'addItem:',quititem); send(root,'setSubmenu:',appmenu); send(menu,'addItem:',root)
        editroot=new('NSMenuItem'); editmenu=send(send(cls('NSMenu'),'alloc'),'initWithTitle:',ns('Edit'))
        for title, action, key in [('Undo','undo:','z'),('Cut','cut:','x'),('Copy','copy:','c'),('Paste','paste:','v'),('Select All','selectAll:','a')]:
            item=send(send(cls('NSMenuItem'),'alloc'),'initWithTitle:action:keyEquivalent:',ns(title),sel(action),ns(key))
            send(editmenu,'addItem:',item)
        send(editroot,'setSubmenu:',editmenu); send(menu,'addItem:',editroot); send(self.app,'setMainMenu:',menu)
        self.window=send(send(cls('NSWindow'),'alloc'),'initWithContentRect:styleMask:backing:defer:',rect(0,0,1120,820),15,2,False,
                         argtypes=[Rect,C.c_ulong,C.c_ulong,C.c_bool])
        send(self.window,'setTitle:',ns('Gamepad MIDI'))
        send(self.window,'setMinSize:',Size(900,650),argtypes=[Size])
        send(self.window,'setDelegate:',self.delegate)
        config=new('WKWebViewConfiguration')
        controller=send(config,'userContentController')
        send(controller,'addScriptMessageHandler:name:',self.delegate,ns('native'))
        self.web=send(send(cls('WKWebView'),'alloc'),'initWithFrame:configuration:',rect(0,0,1120,820),config,argtypes=[Rect,P])
        send(self.web,'setAutoresizingMask:',18,argtypes=[C.c_ulong])
        send(self.window,'setContentView:',self.web)
        url=send(cls('NSURL'),'fileURLWithPath:',ns(str(Path(html).resolve())))
        parent=send(cls('NSURL'),'fileURLWithPath:',ns(str(Path(html).resolve().parent)))
        send(self.web,'loadFileURL:allowingReadAccessToURL:',url,parent)
        send(self.window,'center'); send(self.window,'makeKeyAndOrderFront:',None)
        send(self.app,'activateIgnoringOtherApps:',True,argtypes=[C.c_bool])
        self.timer=send(cls('NSTimer'),'timerWithTimeInterval:target:selector:userInfo:repeats:',1/120,self.delegate,sel('tick:'),None,True,
                        argtypes=[C.c_double,P,P,P,C.c_bool])
        loop=send(cls('NSRunLoop'),'mainRunLoop')
        send(loop,'addTimer:forMode:',self.timer,ns('kCFRunLoopCommonModes'))

    def add(self, target, selector, result, args, handler, encoding):
        def safe(*values):
            try: return handler(*values[2:])
            except Exception:
                import traceback
                traceback.print_exc()
                return 0
        callback=C.CFUNCTYPE(result,P,P,*args)(safe)
        self.callbacks.append(callback)
        if not objc.class_addMethod(target,sel(selector),C.cast(callback,P),encoding):
            raise RuntimeError(f'Cannot register {selector}')

    def tick(self, timer):
        pool=new('NSAutoreleasePool')
        try: self.on_tick()
        finally: send(pool,'drain',restype=None)

    def message(self, controller, message):
        body=string(send(message,'body'))
        if len(body)>262144: return
        self.on_action(json.loads(body))

    def evaluate(self, script):
        send(self.web,'evaluateJavaScript:completionHandler:',ns(script),None)

    def update(self, state):
        if self.ready:
            payload=json.dumps(state,ensure_ascii=True)
            if payload!=self.last_state:
                self.last_state=payload
                self.evaluate('window.receive('+payload+')')

    def choose_file(self, save=False):
        panel=send(cls('NSSavePanel' if save else 'NSOpenPanel'),'savePanel' if save else 'openPanel')
        if save: send(panel,'setNameFieldStringValue:',ns('Gamepad-MIDI-profile.json'))
        else:
            send(panel,'setAllowsMultipleSelection:',False,argtypes=[C.c_bool])
            send(panel,'setCanChooseDirectories:',False,argtypes=[C.c_bool])
        if send(panel,'runModal',restype=C.c_long)!=1: return None
        return Path(string(send(send(panel,'URL'),'path')))

    def terminate(self, sender):
        if not self.quitting:
            self.quitting=True
            send(self.timer,'invalidate',restype=None)
            self.on_close()
        return 1

    def close_window(self, window):
        send(self.app,'terminate:',None)
        return True

    def run(self): send(self.app,'run',restype=None)
