#!/usr/bin/env python3
import os, sys, json, subprocess, stat, hashlib, threading, queue, webbrowser, urllib.request, urllib.parse, time, tempfile, re, shutil
from pathlib import Path

def disks():
    if sys.platform != 'win32': return []
    script = "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; Get-Disk | Where-Object {$_.BusType -eq 'USB' -and -not $_.IsBoot -and -not $_.IsSystem -and -not $_.IsReadOnly -and -not $_.IsOffline} | Select-Object Number,FriendlyName,SerialNumber,UniqueId,Size | ConvertTo-Json -Compress"
    raw = subprocess.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',script], creationflags=0x08000000, timeout=15).decode('utf-8',errors='replace').strip()
    if not raw: return []
    data=json.loads(raw)
    if isinstance(data,dict): data=[data]
    return [dict(path='Disco '+str(d['Number']),model=d.get('FriendlyName'),size=d['Size'],serial=d.get('SerialNumber'),uid=d.get('UniqueId')) for d in data]
def eligible(d): return True
def identity(d): return [d['path'],d['size'],d['serial'],d['uid']]
import tkinter as tk
from tkinter import ttk,filedialog,messagebox
root=tk.Tk(); root.title('Naldo USB Creator'); root.geometry('700x610'); root.minsize(580,500); root.configure(bg='#10232d')
style=ttk.Style(); style.theme_use('clam'); style.configure('TButton',padding=9,font=('Sans',11)); style.configure('TProgressbar',background='#27a879',troughcolor='#dce7e5'); style.configure('TCombobox',padding=6)
main=tk.Frame(root,bg='#10232d',padx=28,pady=22); main.pack(fill='both',expand=True)
def label(t,size=11,color='#d3e5e9'):
    return tk.Label(main,text=t,font=('Sans',size),fg=color,bg='#10232d',anchor='w',justify='left',wraplength=610)
label('NALDO  USB CREATOR',23,'white').pack(fill='x'); label('Windows • versão 2.1 Advanced Alpha').pack(fill='x',pady=(0,20))
iso=tk.StringVar(); choice=tk.StringVar(); status=tk.StringVar(value='Prévia: download e detecção USB. Gravação desativada.'); progress=tk.DoubleVar(); items=[]; busy=False; q=queue.Queue()
label('1. Selecione a imagem ISO',13,'white').pack(fill='x'); row=tk.Frame(main,bg='#10232d'); row.pack(fill='x',pady=(6,16)); entry=ttk.Entry(row,textvariable=iso); entry.pack(side='left',fill='x',expand=True)
def browse():
    p=filedialog.askopenfilename(filetypes=[('Imagem ISO ou IMG','*.iso *.img'),('Todos os arquivos','*')]);
    if p: iso.set(p)
browsebtn=ttk.Button(row,text='Procurar',command=browse); browsebtn.pack(side='left',padx=(8,0))
def download_iso():
    links={'Windows 11':'https://www.microsoft.com/pt-br/software-download/windows11','Windows 10':'https://www.microsoft.com/pt-br/software-download/windows10ISO','Ubuntu':'https://ubuntu.com/download/desktop','Linux Mint':'https://linuxmint.com/download.php','Debian':'https://www.debian.org/distrib/','Fedora':'https://fedoraproject.org/workstation/download','Zorin OS':'https://zorin.com/os/download/','Kubuntu':'https://kubuntu.org/getkubuntu/','Lubuntu':'https://lubuntu.me/downloads/','Xubuntu':'https://xubuntu.org/download/','openSUSE':'https://get.opensuse.org/','Pop!_OS':'https://system76.com/pop/','Manjaro':'https://manjaro.org/products/download/x86'}
    direct={'Ubuntu':'https://releases.ubuntu.com/24.04/ubuntu-24.04.5.1-desktop-amd64.iso'}
    win=tk.Toplevel(root); win.title('Baixar ISO'); win.geometry('590x620'); win.transient(root); win.grab_set()
    frame=ttk.Frame(win,padding=20); frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Escolha Windows ou Linux',font=('Sans',14)).pack(anchor='w')
    pick=ttk.Combobox(frame,values=list(links),state='readonly'); pick.pack(fill='x',pady=8); pick.current(0)
    url=tk.StringVar(); msg=tk.StringVar(); pct=tk.DoubleVar(); events=queue.Queue(); cancel=threading.Event(); active=False
    ttk.Label(frame,text='Link direto HTTPS da ISO (quando necessário)').pack(anchor='w'); field=ttk.Entry(frame,textvariable=url); field.pack(fill='x',pady=5)
    def change(event=None):
        url.set(direct.get(pick.get(),'')); msg.set('Pronto para baixar.' if url.get() else 'Abra o site oficial, gere ou copie o link direto da ISO e cole acima.')
    pick.bind('<<ComboboxSelected>>',change); change()
    def open_page():
        if not webbrowser.open(links[pick.get()]): messagebox.showerror('Download','Não foi possível abrir o navegador.',parent=win)
    official=ttk.Button(frame,text='Abrir site oficial para obter link',command=open_page); official.pack(fill='x',pady=5)
    ttk.Label(frame,text='Acelerador: conexões simultâneas').pack(anchor='w',pady=(8,0))
    connections=ttk.Combobox(frame,values=('1','2','4','8','16'),state='readonly'); connections.set('8'); connections.pack(fill='x',pady=5)
    def task(link,system,workers):
        tmp=None
        try:
            if urllib.parse.urlsplit(link).scheme!='https': raise ValueError('Use um link HTTPS direto da ISO.')
            request=urllib.request.Request(link,headers={'User-Agent':'Mozilla/5.0'})
            with urllib.request.urlopen(request,timeout=20) as response:
                if urllib.parse.urlsplit(response.geturl()).scheme!='https': raise ValueError('Redirecionamento inseguro.')
                if response.headers.get_content_type() in ('text/html','text/plain','application/json'): raise ValueError('Este link é uma página, não uma ISO. Copie o endereço do botão de download.')
                name=urllib.parse.unquote(urllib.parse.urlsplit(response.geturl()).path.rsplit('/',1)[-1]); name=response.headers.get_filename() or name
                name=Path(name).name
                if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._ -]*',name): raise ValueError('Nome de arquivo inválido.')
                if not name.lower().endswith('.iso'): raise ValueError('O link não retornou um nome de arquivo ISO.')
                folder=Path.home()/'Downloads'; folder.mkdir(exist_ok=True); dest=folder/name
                total=int(response.headers.get('Content-Length') or 0); n=0; t=time.monotonic()
                with tempfile.NamedTemporaryFile(dir=folder,prefix='.naldo-',suffix='.part',delete=False) as f:
                    tmp=Path(f.name)
                    # Probe actual range support; fall back to the original stream.
                    parallel=False
                    validator=response.headers.get('ETag') or response.headers.get('Last-Modified')
                    if validator and validator.startswith('W/'): validator=None
                    if workers>1 and total>1024*1024 and validator:
                        try:
                            req=urllib.request.Request(response.geturl(),headers={'Range':'bytes=0-0','If-Range':validator,'Accept-Encoding':'identity'})
                            with urllib.request.urlopen(req,timeout=20) as probe:
                                parallel=(probe.status==206 and probe.headers.get('Content-Range')==f'bytes 0-0/{total}' and urllib.parse.urlsplit(probe.geturl()).scheme=='https' and len(probe.read(2))==1)
                        except Exception: parallel=False
                    if parallel:
                        response.close(); f.truncate(total); f.flush()
                        from concurrent.futures import ThreadPoolExecutor
                        lock=threading.Lock(); failed=threading.Event(); counts=[0]*workers
                        def segment(i):
                            lo=total*i//workers; hi=total*(i+1)//workers-1
                            req=urllib.request.Request(link,headers={'Range':f'bytes={lo}-{hi}','If-Range':validator,'Accept-Encoding':'identity','User-Agent':'Mozilla/5.0'})
                            try:
                                with urllib.request.urlopen(req,timeout=20) as r, open(tmp,'r+b',buffering=0) as out:
                                    if r.status!=206 or r.headers.get('Content-Range')!=f'bytes {lo}-{hi}/{total}' or urllib.parse.urlsplit(r.geturl()).scheme!='https': raise IOError('Servidor recusou uma parte do download.')
                                    out.seek(lo)
                                    while counts[i]<hi-lo+1:
                                        if cancel.is_set() or failed.is_set(): raise InterruptedError('Download interrompido.')
                                        data=r.read(min(256*1024,hi-lo+1-counts[i]))
                                        if not data: raise IOError('Parte incompleta.')
                                        if out.write(data)!=len(data): raise IOError('Falha ao salvar parte.')
                                        with lock:
                                            counts[i]+=len(data); nnow=sum(counts)
                                            events.put(('progress',(nnow,total,nnow/max(time.monotonic()-t,.01),workers)))
                            except Exception:
                                failed.set(); raise
                        with ThreadPoolExecutor(max_workers=workers) as pool:
                            futures=[pool.submit(segment,i) for i in range(workers)]
                            for future in futures: future.result()
                        n=sum(counts)
                    else:
                        while True:
                            if cancel.is_set(): raise InterruptedError('Download cancelado.')
                            data=response.read(256*1024)
                            if not data: break
                            f.write(data); n+=len(data)
                            events.put(('progress',(n,total,n/max(time.monotonic()-t,.01),1)))
                if not n or (total and n!=total): raise IOError('Download incompleto.')
                if cancel.is_set(): raise InterruptedError('Download cancelado.')
                with tmp.open('rb') as f:
                    f.seek(32769); signature=f.read(5)
                if signature!=b'CD001': raise ValueError('Arquivo não reconhecido como ISO9660.')
                # Never overwrite an existing download.
                i=1
                while True:
                    try: os.rename(tmp,dest); break
                    except FileExistsError: dest=folder/(Path(name).stem+f'-{i}.iso'); i+=1
                events.put(('done',(str(dest),system)))
        except Exception as e: events.put(('error',str(e)))
        finally:
            if tmp: tmp.unlink(missing_ok=True)
    def begin():
        nonlocal active
        if active: return
        link=url.get().strip()
        if not link: messagebox.showinfo('Link necessário','Obtenha o link direto no site oficial e cole no campo acima.',parent=win); return
        active=True; cancel.clear(); pct.set(0); msg.set('Conectando ao servidor...'); go.config(state='disabled'); field.config(state='disabled'); pick.config(state='disabled'); connections.config(state='disabled'); stop.config(state='normal'); threading.Thread(target=task,args=(link,pick.get(),int(connections.get())),daemon=True).start()
    go=ttk.Button(frame,text='BAIXAR ISO AGORA',command=begin); go.pack(fill='x',pady=5)
    ttk.Progressbar(frame,variable=pct,maximum=100).pack(fill='x',pady=8)
    ttk.Label(frame,textvariable=msg,wraplength=500).pack(fill='x')
    stop=ttk.Button(frame,text='Cancelar download',command=cancel.set,state='disabled'); stop.pack(fill='x',pady=5)
    def close_download():
        if active: cancel.set(); msg.set('Cancelando...')
        else: win.destroy()
    def update_download():
        nonlocal active
        last=None
        while not events.empty():
            k,v=events.get()
            if k=='progress': last=v; continue
            active=False; go.config(state='normal'); field.config(state='normal'); pick.config(state='readonly'); connections.config(state='readonly'); stop.config(state='disabled')
            if k=='done':
                path,system=v; iso.set(path); pct.set(100); msg.set('Download concluído: '+Path(path).name)
                if system.startswith('Windows'): messagebox.showwarning('Windows','ISO baixada. A gravação ainda está desativada nesta prévia.',parent=win)
                else: messagebox.showinfo('Download','ISO baixada e selecionada. Confira o SHA-256 oficial antes de gravar.',parent=win)
                win.destroy(); return
            msg.set(v); last=None
        if last and active:
            n,total,speed,used=last; pct.set(n/total*100 if total else 0); msg.set(f'{n/1048576:.1f} MB / '+(f'{total/1048576:.1f} MB • {n/total*100:.1f}%' if total else 'tamanho desconhecido')+f' • {speed/1048576:.2f} MB/s • {used} conexão(ões)')
        win.after(200,update_download)
    def use_file():
        if not active: browse(); win.destroy()
    ttk.Button(frame,text='Selecionar ISO já baixada',command=use_file).pack(fill='x',pady=5)
    win.protocol('WM_DELETE_WINDOW',close_download); win.after(200,update_download)

downloadbtn=ttk.Button(row,text='Baixar ISO',command=download_iso); downloadbtn.pack(side='left',padx=(8,0))
label('2. Escolha o dispositivo USB',13,'white').pack(fill='x'); row2=tk.Frame(main,bg='#10232d'); row2.pack(fill='x',pady=(6,12)); combo=ttk.Combobox(row2,textvariable=choice,state='readonly'); combo.pack(side='left',fill='x',expand=True)
def refresh():
    global items
    try:
        old=identity(items[combo.current()]) if 0<=combo.current()<len(items) else None
        items=[d for d in disks() if eligible(d)]; combo['values']=[f"{d['path']}  |  {d.get('model') or 'USB'}  |  {int(d['size'])/1e9:.1f} GB" for d in items]; choice.set('');
        for i,d in enumerate(items):
            if identity(d)==old: combo.current(i)
        if not items: status.set('Nenhum dispositivo USB elegível encontrado.')
    except Exception as e: status.set(str(e))
refreshbtn=ttk.Button(row2,text='Atualizar',command=refresh); refreshbtn.pack(side='left',padx=(8,0))
def advanced():
    from unattend import OPTIONS, generate
    win=tk.Toplevel(root); win.title('Personalização do Windows 11'); win.transient(root); win.grab_set()
    f=ttk.Frame(win,padding=18); f.pack(fill='both',expand=True)
    ttk.Label(f,text='Opções avançadas de instalação',font=('Sans',14)).pack(anchor='w')
    vars={}
    for k,title in OPTIONS:
        vars[k]=tk.BooleanVar(value=False)
        ttk.Checkbutton(f,text=title,variable=vars[k]).pack(anchor='w',pady=2)
    name=tk.StringVar(value='Naldo'); ttk.Label(f,text='Nome da conta local').pack(anchor='w'); ttk.Entry(f,textvariable=name).pack(fill='x')
    ttk.Label(f,text='Experimental: a compatibilidade depende da versão do Windows. Use ISO x64 em português do Brasil para a opção de idioma. Conta local sem senha inicial: configure uma senha após instalar. Não altera a ISO nem grava discos.',wraplength=480).pack(fill='x',pady=8)
    def save():
        try:
            opts={k:v.get() for k,v in vars.items()}
            if not any(opts.values()): raise ValueError('Selecione pelo menos uma opção.')
            data=generate(opts,name.get())
            if not messagebox.askyesno('Confirmar','As opções de hardware podem deixar o sistema sem suporte. Desativar criptografia reduz a proteção dos dados. Deseja exportar?',default='no',parent=win): return
            folder=filedialog.askdirectory(parent=win,title='Escolha uma pasta ou a raiz do pendrive de instalação já preparado')
            if not folder: return
            dest=Path(folder)/'autounattend.xml'
            with dest.open('xb') as out: out.write(data)
            messagebox.showinfo('Exportado',str(dest)+'\nUse na raiz de uma mídia Windows já preparada. Valide em máquina virtual antes de usar.',parent=win)
        except Exception as e: messagebox.showerror('Personalização',str(e),parent=win)
    ttk.Button(f,text='Exportar autounattend.xml',command=save).pack(fill='x')
    def requested():
        for v in vars.values(): v.set(True)
        name.set('Naldo')
    ttk.Button(f,text='Selecionar perfil Naldo (todas as opções)',command=requested).pack(fill='x',pady=4)
    ttk.Button(f,text='Fechar',command=win.destroy).pack(fill='x')
ttk.Button(main,text='PERSONALIZAR INSTALAÇÃO DO WINDOWS',command=advanced).pack(fill='x',pady=4)
label('Prévia segura: gravação e formatação desativadas.',11,'#ffcf80').pack(fill='x',pady=(5,15)); ttk.Progressbar(main,variable=progress,maximum=100).pack(fill='x'); tk.Label(main,textvariable=status,bg='#10232d',fg='white',wraplength=610,justify='left',anchor='w').pack(fill='x',pady=10)
ttk.Button(main,text='INICIAR GRAVAÇÃO (em desenvolvimento)',state='disabled').pack(fill='x',pady=8)
ttk.Button(main,text='FORMATAR PENDRIVE (em desenvolvimento)',state='disabled').pack(fill='x',pady=4)
label('Desenvolvido por Naldo Silva',10).pack(side='bottom',fill='x')
refresh()
root.mainloop()
