"""Desktop entry. The worker only reads device state. Start is an explicit selection."""
import ctypes
import queue
import sys
import threading
import copy
import os
from pathlib import Path
import diagnostics
from datetime import datetime


def choose(scan, version):
    owner=getattr(scan,"__self__",None)
    journal=getattr(owner,"journal",None)
    try:
        if sys.platform=="win32":
            ctypes.windll.user32.SetProcessDPIAware()
        import tkinter as tk
        root=tk.Tk()
    except Exception:
        if sys.platform=="win32":
            hint=journal.fallback("APP03") if journal else ""
            ctypes.windll.user32.MessageBoxW(None,"无法载入检测窗口，请核对完整安装包。\n"+hint,"FGOCapture",16)
            return []
        return console(scan)
    win=Window(root,tk,scan,version,getattr(owner,"desktop",None))
    return win.show()


def console(scan):
    while True:
        rows=scan()
        print("\n设备兼容性检测    未修改代理、映射或证书")
        for n,row in enumerate(rows,1):
            d=row.device
            print(f"[{n}] {d.instance} {d.serial}  Android {d.android or '?'} / SDK {d.sdk or '?'}  {d.client}")
            print(row.status, row.reason, row.next_step)
        try:
            cmd=input("R 重新检测，输入可用实例序号选择，回车退出 > ").strip()
            if cmd.lower()=="r":
                continue
            if not cmd:
                return []
            if cmd.isdecimal() and len(cmd)<5 and 1<=int(cmd)<=len(rows):
                item=rows[int(cmd)-1]
                if item.ready and input("开始将改变所选实例的代理，旧系统可能临时挂载证书。输入 START 确认 > ").strip()=="START":
                    return [item]
        except (OSError,EOFError):
            return []


NAVY="#132d42"
TEAL="#006f66"
TEXT="#142f44"
MUTED="#4c6275"
BG="#f1f5f8"
WHITE="#ffffff"
LINE="#d6e0e7"


def identity(d):
    return d.binding or ("serial",d.serial)

def defaults(rows,declined,preferred):
    candidates=[i for i,r in enumerate(rows) if r.ready and identity(r.device) not in declined]
    def priority(i):
        d=rows[i].device
        return (identity(d) not in preferred,not (d.existing_trust or d.root),
                len(d.choices)>1,int(d.number) if d.number else 999999,d.serial)
    result=set()
    for i in sorted(candidates,key=priority):
        d=rows[i].device
        if all(d.channel_group!=rows[j].device.channel_group for j in result):
            result.add(i)
    return result

class Window:
    def __init__(self,root,tk,scan,version,runner=None):
        self.root,self.tk,self.scan,self.version=root,tk,scan,version
        self.runner=runner
        self.journal=getattr(getattr(scan,"__self__",None),"journal",None) or diagnostics.Journal(Path.cwd())
        self.saving=False
        self.report_path=None
        self.report_folder=self.journal.folder
        self.report_text=""
        self.report_error=False
        self.report_queue=queue.Queue()
        self.mode="scan"
        self.cleaning=False
        self.declined,self.preferred,self.games=set(),set(),{}
        self.paths={}
        self.regions={}
        self.unsafe=False
        self.caption=""
        self.rows,self.result,self.selected=[],[],set()
        self.loading=False
        self.messages=queue.Queue()
        self.zoom=100
        self.base=max(1,root.winfo_fpixels("1i")/96)
        root.title("FGOCapture  |  设备检测")
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW",self.close)
        root.bind("<Escape>",self.close)
        root.bind("<F5>",self.refresh)
        root.bind("<F6>",self.scale)
        root.bind("<F7>",self.export)
        root.report_callback_exception=self.callback_error
        root.bind_all("<MouseWheel>",lambda e:self.scroll(-int(e.delta/120)))
        for key,n in (("<Prior>",-1),("<Next>",1)):
            root.bind(key,lambda e,n=n:self.scroll(n,"pages"))
        self.layout()
        self.refresh()

    def p(self,v):
        return round(v*self.factor)

    def font(self,size,bold=False):
        return ("Microsoft YaHei UI",-self.p(size),"bold" if bold else "normal")

    def label(self,parent,value,size=14,color=TEXT,bold=False,**opts):
        return self.tk.Label(parent,text=value,bg=parent["bg"],fg=color,font=self.font(size,bold),
                             bd=0,padx=0,pady=0,anchor="w",justify="left",**opts)

    def button(self,parent,text,fn,bg=WHITE,color=TEXT):
        return self.tk.Button(parent,text=text,command=fn,font=self.font(14,True),
            fg=color,bg=bg,activeforeground=color,activebackground="#085e5a" if bg==TEAL else "#dfebef",
            disabledforeground="#708191",relief="flat",bd=0,highlightthickness=1,
            highlightbackground=LINE,highlightcolor=TEAL,cursor="hand2",padx=self.p(16),pady=self.p(8))

    def layout(self):
        tk,root=self.tk,self.root
        for child in root.winfo_children():
            child.destroy()
        self.factor=self.base*self.zoom/100
        p=self.p
        sw,sh=root.winfo_screenwidth(),root.winfo_screenheight()
        w,h=min(p(840),sw-36),min(p(510),sh-110)
        root.minsize(min(w,p(565)),min(h,p(410)))
        root.geometry(f"{w}x{h}+{(sw-w)//2}+{max(0,(sh-h)//2-26)}")
        top=tk.Frame(root,bg=NAVY)
        top.pack(fill="x")
        mark=tk.Canvas(top,bg=NAVY,width=p(42),height=p(44),highlightthickness=0)
        mark.pack(side="left",padx=(p(24),p(14)),pady=p(17))
        mark.create_oval(p(2),p(3),p(40),p(41),outline="#48d8bd",width=p(2))
        mark.create_line(*map(p,(5,23,13,23,18,13,23,31,28,21,37,21)),
                         fill="#70ecd1",width=p(3),joinstyle="round")
        name=tk.Frame(top,bg=NAVY)
        name.pack(side="left")
        self.heading=self.label(name,"设备兼容性检测",21,WHITE,True)
        self.heading.pack(anchor="w")
        self.label(name,"FGOCapture    "+self.version,12,"#b6c9d7").pack(anchor="w",pady=(p(3),0))
        zoom=self.button(top,f"{self.zoom}%  ·  缩放",self.scale,"#22465d",WHITE)
        zoom.configure(activebackground="#31566d",font=self.font(12))
        zoom.pack(side="right",padx=p(24))
        self.export_button=self.button(top,"导出错误报告  F7",self.export,"#daf5ef","#075952")
        self.export_button.configure(takefocus=False)
        self.export_button.pack(side="right")
        foot=tk.Frame(root,bg=WHITE)
        foot.pack(side="bottom",fill="x")
        bar=tk.Frame(foot,bg=WHITE)
        bar.pack(side="bottom",fill="x",padx=p(24),pady=(p(8),p(16)))
        self.quit=self.button(bar,"退出",self.close,BG)
        self.quit.pack(side="left")
        self.start=self.button(bar,"开始抓包",self.submit,TEAL,WHITE)
        self.start.pack(side="right")
        self.retry=self.button(bar,"重新检测",self.refresh,"#e4efef",TEAL)
        self.retry.pack(side="right",padx=p(10))
        self.connect=None
        if self.runner and os.environ.get("FGO_ADB_CONNECTED_ONLY")!="1":
            self.connect=self.button(bar,"连接本机",lambda:self.refresh(connect=True),BG)
            self.connect.pack(side="right")
        self.notice=self.label(foot,"",13,MUTED)
        self.notice.pack(fill="x",padx=p(24),pady=(p(12),0))
        self.notice.bind("<Configure>",lambda e:self.notice.configure(wraplength=max(100,e.width-5)))
        self.report_bar=tk.Frame(foot,bg="#eaf4f7")
        self.other=self.button(self.report_bar,"另选位置",self.choose_folder,WHITE)
        self.other.pack(side="right",padx=(p(6),p(24)),pady=p(8))
        self.open_dir=self.button(self.report_bar,"打开文件夹",self.open_report,WHITE,TEAL)
        self.open_dir.pack(side="right")
        self.report_hint=self.label(self.report_bar,"",13,TEAL,True)
        self.report_hint.pack(fill="x",padx=p(24),pady=(p(9),p(3)))
        self.report_hint.bind("<Configure>",lambda e:self.report_hint.configure(wraplength=max(90,e.width-5)))
        self.report_entry=tk.Text(self.report_bar,height=2,width=1,wrap="char",font=self.font(12),
            fg=TEXT,bg="#eaf4f7",bd=0,highlightthickness=0,takefocus=False)
        self.report_entry.pack(fill="x",padx=p(24),pady=(0,p(9)))
        self.show_report()
        summary=tk.Frame(root,bg=BG)
        summary.pack(fill="x",padx=p(24),pady=(p(18),p(5)))
        self.summary=self.label(summary,"",17,TEXT,True)
        self.summary.pack(side="left")
        self.info=self.label(summary,"只读检测",13,TEAL)
        self.info.pack(side="right")
        self.subtitle=self.label(root,"",13,MUTED)
        self.subtitle.pack(fill="x",padx=p(24),pady=(0,p(12)))
        self.subtitle.bind("<Configure>",lambda e:self.subtitle.configure(wraplength=max(50,e.width-5)))
        box=tk.Frame(root,bg=BG)
        box.pack(fill="both",expand=True,padx=(p(22),p(6)),pady=(0,p(10)))
        self.canvas=tk.Canvas(box,bg=BG,highlightthickness=0,bd=0)
        self.scrollbar=tk.Scrollbar(box,orient="vertical",command=self.canvas.yview)
        self.scrollbar.pack(side="right",fill="y",padx=(p(3),0))
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.pack(fill="both",expand=True)
        self.list=tk.Frame(self.canvas,bg=BG)
        pane=self.canvas.create_window(0,0,window=self.list,anchor="nw")
        self.list.bind("<Configure>",lambda e:self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>",lambda e:self.canvas.itemconfigure(pane,width=e.width))
        self.draw()

    def show_report(self):
        self.export_button.configure(state="disabled" if self.saving else "normal")
        if not self.report_text:
            return
        first=not self.report_bar.winfo_manager()
        self.report_bar.pack(side="top",fill="x")
        self.report_hint.configure(text=self.report_text,fg="#a63832" if self.report_error else TEAL)
        self.open_dir.configure(state="normal" if self.report_path and not self.saving else "disabled")
        self.other.configure(state="disabled" if self.saving else "normal")
        self.report_entry.configure(state="normal")
        self.report_entry.delete("1.0","end")
        self.report_entry.insert("1.0",str(self.report_path or self.report_folder))
        self.report_entry.see("end")
        self.report_entry.configure(state="disabled")
        if first and self.root.state()=="normal" and self.root.winfo_height()>1:
            height=min(self.root.winfo_screenheight()-110,self.root.winfo_height()+self.p(96))
            self.root.geometry(f"{self.root.winfo_width()}x{height}")

    def choose_folder(self):
        if self.saving:
            return
        try:
            from tkinter import filedialog
            folder=filedialog.askdirectory(parent=self.root,title="选择本地报告目录（请勿选游戏导入目录）")
        except Exception:
            self.save_error()
            return
        if folder:
            self.export(folder=Path(folder))
        else:
            self.journal.add("CANCEL","导出报告")
            self.report_error=False
            self.report_text="已取消另存，未创建新报告。可再次选择位置。"
            self.show_report()

    def open_report(self):
        if self.report_path:
            try:
                os.startfile(str(self.report_path.parent))
            except OSError:
                self.journal.add("REP02","导出报告")
                self.report_error=True
                self.report_text="文件夹未打开，请按下方路径查看。"
                self.show_report()

    def save_error(self):
        self.saving=False
        self.journal.add("REP01","导出报告")
        self.report_error=True
        self.report_text="报告未保存。请检查空间和权限，或另选本地位置。"
        self.show_report()

    def export(self,event=None,folder=None):
        if self.saving:
            return
        self.report_folder=folder or self.report_folder
        self.report_path=None
        self.saving=True
        self.report_error=False
        self.report_text="正在保存本次诊断快照，仅存本机…"
        self.show_report()
        self.snapshot_time=datetime.now().strftime("%H:%M:%S")
        snapshot=self.journal.snapshot()
        def write():
            try:
                path=self.journal.save(self.report_folder,snapshot)
            except Exception:
                path=None
            self.report_queue.put(path)
        try:
            threading.Thread(target=write).start()
        except RuntimeError:
            self.save_error()
            return
        self.root.after(60,self.check_report)

    def check_report(self):
        try:
            self.report_path=self.report_queue.get_nowait()
        except queue.Empty:
            self.root.after(60,self.check_report)
            return
        self.saving=False
        if not self.report_path:
            self.save_error()
            return
        self.report_text=f"已保存 {self.snapshot_time} 快照，仅存本机。分享前请先查看。"
        self.show_report()

    def callback_error(self,*ignored):
        self.journal.add("APP03","界面")
        self.report_error=True
        self.report_text="界面操作异常。请核对任务状态，可导出错误报告。"
        self.show_report()

    def scale(self,event=None):
        self.zoom={100:125,125:150,150:100}[self.zoom]
        self.layout()

    def scroll(self,n,mode="units"):
        if self.list.winfo_height()>self.canvas.winfo_height():
            self.canvas.yview_scroll(n,mode)

    def draw(self):
        tk,p=self.tk,self.p
        for child in self.list.winfo_children():
            child.destroy()
        self.canvas.yview_moveto(0)
        ready=sum(row.ready for row in self.rows)
        total=sum(row.device.counted for row in self.rows)
        skipped=max((row.device.skipped for row in self.rows),default=0)
        self.heading.configure(text={"scan":"设备兼容性检测","active":"抓包进度","done":"本次结果"}[self.mode])
        self.summary.configure(text="正在检测设备…" if self.loading else f"在线实例 {total} 台    ·    {ready} 台可尝试")
        note=f"{skipped} 个共享或待核实地址未计入。" if skipped else ""
        keys=[r.device.channel_group for r in self.rows if r.ready]
        helptext="同一渠道默认选一台，可勾选其他实例切换。" if len(set(keys))<len(keys) else "核对实例和渠道后点击开始。"
        if self.connect:
            self.connect.configure(state="disabled" if self.loading or self.mode!="scan" else "normal")
            helptext+="缺少实例时可点「连接本机」，模拟器可能提示授权。"
        self.subtitle.configure(text="正在读取系统版本、连接状态和抓包条件。" if self.loading else note+(
            helptext if ready else "请按下方提示处理，再重新检测。"))
        self.retry.configure(state="disabled" if self.loading else "normal")
        self.controls={}
        for i,row in enumerate(self.rows):
            d=row.device
            ready=row.ready
            good=ready or row.status=="已生成"
            blocked=row.status in ("恢复待核对","连接中断","Root 被拒绝","引擎异常","无法写入","空间不足","文件已变化") or (self.mode=="scan" and not ready)
            accent,tint=((TEAL,"#ddf5ee") if good else ("#a63832","#fdebe6") if blocked else ("#305773","#e4edf4"))
            card=tk.Frame(self.list,bg=WHITE,highlightthickness=1,highlightbackground=LINE)
            card.pack(fill="x",pady=(0,p(10)),padx=2)
            tk.Frame(card,width=p(4),bg=accent).pack(side="left",fill="y")
            inner=tk.Frame(card,bg=WHITE)
            inner.pack(fill="x",expand=True,padx=p(16),pady=p(12))
            head=tk.Frame(inner,bg=WHITE)
            head.pack(fill="x")
            badge=self.label(head,"可尝试抓包" if ready else row.status,13,accent,True)
            badge.configure(bg=tint,padx=p(10),pady=p(4))
            badge.pack(side="right")
            if ready:
                var=tk.BooleanVar(value=i in self.selected)
                cb=tk.Checkbutton(head,variable=var,bg=WHITE,activebackground=WHITE,cursor="hand2",
                                  command=lambda i=i:self.toggle(i),bd=0,highlightthickness=1)
                cb.pack(side="left",padx=(0,p(5)))
                self.controls[i]=(var,card)
            label=(f"{d.instance if d.instance!='未知' else '实例'}  ·  {d.serial}     {self.regions.get(d.serial) or d.client}" if d.serial else "设备连接")
            title=self.label(head,label,16,TEXT,True)
            title.pack(side="left",fill="x",expand=True)
            title.bind("<Configure>",lambda e,t=title:t.configure(wraplength=max(80,e.width-4)))
            if ready:
                title.configure(cursor="hand2")
                title.bind("<Button-1>",lambda e,i=i:self.toggle(i))
            if d.serial:
                android=d.android if d.android not in ("","?") else "未知"
                group=f"    ·    已归并 {len(d.aliases)} 个地址" if len(d.aliases)>1 else ""
                if self.mode=="scan" and d.key and d.key!="unknown":
                    group+="    ·    按客户端识别，账号区服待确认"
                self.label(inner,f"Android {android}   /   SDK {d.sdk or '未知'}{group}",13,MUTED).pack(anchor="w",pady=(0,p(5)))
            if ready and len(d.choices)>1:
                menu=tk.Menubutton(inner,text="切换渠道 ▾",font=self.font(13,True),fg=TEAL,bg=BG)
                options=tk.Menu(menu,tearoff=False)
                for choice in d.choices:
                    options.add_command(label=d.choice_name(choice),
                                        command=lambda x=choice,i=i:self.switch(i,x))
                menu.configure(menu=options)
                menu.pack(anchor="w")
            for value,color in ((row.reason,TEXT),(row.next_step,MUTED)):
                line=self.label(inner,value,14,color)
                line.pack(fill="x",pady=(p(2),0))
                line.bind("<Configure>",lambda e,t=line:t.configure(wraplength=max(50,e.width-5)))
            if d.serial in self.paths:
                path=self.paths[d.serial]
                line=self.label(inner,path,13,TEAL)
                line.pack(fill="x",pady=(p(5),0))
                line.bind("<Configure>",lambda e,t=line:t.configure(wraplength=max(50,e.width-5)))
        self.update()
        if self.rows and self.root.state()=="normal":
            extra=96 if self.report_text else 0
            height=min(p(min(910,272+extra+(135 if self.mode=="scan" else 173)*len(self.rows))),self.root.winfo_screenheight()-110)
            sw,sh=self.root.winfo_screenwidth(),self.root.winfo_screenheight()
            width=min(p(840),sw-36)
            self.root.geometry(f"{width}x{height}+{(sw-width)//2}+{max(0,(sh-height)//2-26)}")

    def switch(self,i,choice):
        self.rows[i].device.select_game(choice)
        key=identity(self.rows[i].device)
        self.games[key]=choice
        self.declined.add(key)
        self.preferred.discard(key)
        self.selected.discard(i)
        self.draw()

    def toggle(self,i):
        d=self.rows[i].device
        key=identity(d)
        if i in self.selected:
            self.selected.remove(i)
            self.declined.add(key)
            self.preferred.discard(key)
        else:
            self.declined.discard(key)
            self.selected={j for j in self.selected if self.rows[j].device.channel_group!=d.channel_group}
            self.preferred={identity(self.rows[j].device) for j in self.selected}|{key}
            self.selected.add(i)
        self.update()

    def update(self):
        active=self.mode=="active"
        done=self.mode=="done"
        self.quit.configure(text="正在收尾" if self.cleaning else "停止并恢复" if active else "退出",
                            state="disabled" if self.cleaning else "normal")
        self.info.configure(text="本次任务" if active or done else "只读检测")
        if active or done:
            self.summary.configure(text=f"已选 {len(self.rows)} 台    ·    已生成 {len(self.paths)} 份")
            self.subtitle.configure(text=self.caption,fg="#a63832" if self.unsafe else MUTED)
            self.notice.configure(text="请勿外传导入文件和原始日志。如需排查，可导出脱敏报告。" if done else "停止时会先恢复本次变更，再显示结果。")
            self.start.configure(text="打开导入目录",state="normal" if done and self.paths else "disabled",bg=TEAL if done and self.paths else "#e3e9ef")
            self.retry.configure(state="normal" if done and not self.unsafe else "disabled")
            return
        self.subtitle.configure(fg=MUTED)
        for i,(var,card) in self.controls.items():
            var.set(i in self.selected)
            card.configure(highlightbackground=TEAL if i in self.selected else LINE)
        n=len(self.selected)
        self.start.configure(state="normal" if n else "disabled",bg=TEAL if n else "#e3e9ef",
                             text=f"开始抓包（{n}）" if n else "开始抓包")
        self.notice.configure(text=f"已选 {n} 台。开始后将临时配置代理，旧路径可能挂载证书，运行中的游戏可能关闭。请先保存进度。" if n else
                              "检测不会启动游戏或抓包。")

    def refresh(self,event=None,connect=False):
        if self.loading or self.mode=="active" or self.unsafe:
            return
        self.mode="scan"
        self.paths.clear()
        self.regions.clear()
        self.loading=True
        self.rows=[]
        self.selected.clear()
        self.draw()
        def read():
            try:
                self.messages.put(self.scan(connect=True) if connect else self.scan())
            except (Exception,SystemExit):
                self.journal.add("APP01","检测")
                self.messages.put([])
        threading.Thread(target=read,daemon=True).start()
        self.root.after(70,self.poll)

    def poll(self):
        try:
            self.rows=self.messages.get_nowait()
        except queue.Empty:
            self.root.after(70,self.poll)
            return
        self.loading=False
        for r in self.rows:
            game=self.games.get(identity(r.device))
            if game and game in r.device.choices:
                r.device.select_game(game)
        self.selected=defaults(self.rows,self.declined,self.preferred)
        self.draw()
        if not self.rows:
            self.subtitle.configure(text="检测异常，未启动抓包。请检查 ADB 连接后重新检测。")

    def submit(self):
        if self.mode=="done" and self.paths:
            try:
                os.startfile(os.path.dirname(next(iter(self.paths.values()))))
            except OSError:
                self.notice.configure(text="目录暂时无法打开，请按上方路径核对文件。")
            return
        if self.mode!="scan":
            return
        if not self.loading and self.selected:
            picked=[self.rows[i] for i in sorted(self.selected)]
            if not self.runner:
                self.result=picked
                self.root.destroy()
                return
            self.mode="active"
            self.caption="正在复查选择，随后准备引擎。"
            self.cancel=threading.Event()
            self.rows=[copy.copy(r) for r in picked]
            self.selected.clear()
            for r in self.rows:
                r.ready=False
                r.status,r.reason,r.next_step="准备中","等待启动复查。",""
            self.draw()
            def work():
                try:
                    self.runner(picked,self.messages.put,self.cancel)
                except (Exception,SystemExit,KeyboardInterrupt):
                    self.journal.add("APP04","后台")
                    self.journal.add("END05","收尾")
                    self.messages.put(("done",1,True,False))
            threading.Thread(target=work).start()
            self.root.after(80,self.progress)

    def progress(self):
        changed=False
        while not self.messages.empty():
            event,*args=self.messages.get_nowait()
            changed=True
            if event=="region":
                self.regions[args[0]]=args[1]
            elif event=="cleanup":
                self.caption=args[0]
                self.cleaning=True
                for r in self.rows:
                    if r.status in ("等待数据","仍在等待","准备中") or r.status in diagnostics.STEPS:
                        r.status,r.reason,r.next_step="收尾中","正在核对本次变更，请等待结果。","结束后可再导出报告，查看最终核对记录。"
            elif event=="phase":
                self.caption=args[0]
            elif event=="done":
                rc,self.unsafe,touched=args
                self.cleaning=False
                self.mode="done"
                self.caption=("恢复未确认，暂勿重试。请先核对下方实例。" if self.unsafe else
                    "本次临时配置已收尾。可重新检测。" if touched else "本次已结束。请核对下方结果，可重新检测。")
            else:
                key,status,reason,action,*paths=args
                for r in self.rows:
                    if r.device.serial==key:
                        r.status,r.reason,r.next_step=status,reason,action
                        if len(paths)>1 and paths[1]:
                            self.regions[key]=paths[1]
                        if paths and paths[0]:
                            self.paths[key]=paths[0]
                if event=="row" and not self.cleaning and not self.cancel.is_set():
                    self.caption="可随时停止并恢复。完成后会显示本次文件位置。"
        if changed:
            pos=self.canvas.yview()[0]
            self.draw()
            self.canvas.yview_moveto(pos)
        if self.mode=="active":
            self.root.after(100,self.progress)

    def close(self,event=None):
        if self.cleaning:
            return
        if self.mode=="active":
            if not self.cancel.is_set():
                self.journal.add("STOP","界面")
            self.cancel.set()
            self.caption="正在停止，请等待本次配置恢复。"
            self.update()
            return
        if self.saving:
            self.report_text="正在保存，请稍后再退出。"
            self.show_report()
            return
        self.root.destroy()

    def show(self):
        self.root.mainloop()
        return self.result
