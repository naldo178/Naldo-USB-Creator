#!/usr/bin/env python3
import os, sys, json, subprocess, stat, hashlib, threading, queue, webbrowser, urllib.request, urllib.parse, time, tempfile, re, shutil
from pathlib import Path

FIELDS='NAME,PATH,SIZE,TYPE,TRAN,RM,RO,MODEL,SERIAL,MAJ:MIN,MOUNTPOINTS'
def disks():
    return json.loads(subprocess.check_output(['lsblk','-J','-b','-o',FIELDS],text=True))['blockdevices']
def descendants(d):
    yield d
    for c in d.get('children',[]): yield from descendants(c)
def eligible(d):
    return d['type']=='disk' and d.get('tran')=='usb' and not d.get('ro') and not any(x.get('type') not in ('disk','part') or any(m and not m.startswith(('/media/','/run/media/')) for m in (x.get('mountpoints') or [])) for x in descendants(d))
def identity(d):
    return [d['path'],d['maj:min'],d['size'],d.get('serial'),d.get('model'),os.path.realpath('/sys/class/block/'+d['name'])]
def selected(key):
    return next((d for d in disks() if eligible(d) and identity(d)==key),None)
def emit(kind,value): print(json.dumps([kind,value]),flush=True)
def writer(iso,key):
    d=selected(key)
    if not d: raise RuntimeError('Dispositivo mudou ou não é seguro.')
    with open(iso,'rb') as src:
        st=os.fstat(src.fileno()); size=st.st_size
        if not stat.S_ISREG(st.st_mode) or not 0<size<=int(d['size']): raise RuntimeError('Arquivo inválido ou maior que o pendrive.')
        for x in reversed(list(descendants(d))):
            if any(x.get('mountpoints') or []): subprocess.run(['umount','--',x['path']],check=True)
        d=selected(key)
        if not d or any(any(x.get('mountpoints') or []) for x in descendants(d)): raise RuntimeError('Dispositivo em uso ou alterado.')
        fd=os.open(d['path'],os.O_RDWR|os.O_EXCL|os.O_NOFOLLOW)
        with os.fdopen(fd,'r+b',buffering=0) as out:
            s=os.fstat(out.fileno())
            if not stat.S_ISBLK(s.st_mode) or f'{os.major(s.st_rdev)}:{os.minor(s.st_rdev)}'!=key[1] or not selected(key): raise RuntimeError('Identidade do dispositivo não confere.')
            h=hashlib.sha256(); n=0
            while n<size:
                b=src.read(min(4*1024*1024,size-n))
                if not b: raise RuntimeError('ISO alterada durante a leitura.')
                h.update(b); v=memoryview(b)
                while v:
                    k=out.write(v)
                    if not k: raise RuntimeError('Falha na gravação.')
                    v=v[k:]
                n+=len(b); emit('progress',n/size*75)
            os.fsync(out.fileno()); out.seek(0); h2=hashlib.sha256(); n=0
            emit('status','Verificando dados gravados...')
            while n<size:
                b=out.read(min(4*1024*1024,size-n))
                if not b: raise RuntimeError('Falha na leitura de verificação.')
                h2.update(b); n+=len(b); emit('progress',75+n/size*25)
            if h.digest()!=h2.digest(): raise RuntimeError('Verificação SHA-256 falhou.')
    emit('done','Gravação e verificação concluídas. Remova o pendrive com segurança.')

FORMATS = {
    'FAT32': ('mkfs.vfat', ['-F','32'], 'dosfstools', '0c'),
    'exFAT': ('mkfs.exfat', [], 'exfatprogs', '07'),
    'NTFS': ('mkfs.ntfs', ['-Q'], 'ntfs-3g', '07'),
    'EXT4': ('mkfs.ext4', ['-F'], 'e2fsprogs', '83'),
    'EXT3': ('mkfs.ext3', ['-F'], 'e2fsprogs', '83'),
    'EXT2': ('mkfs.ext2', ['-F'], 'e2fsprogs', '83'),
    'Btrfs': ('mkfs.btrfs', ['-f'], 'btrfs-progs', '83'),
    'XFS': ('mkfs.xfs', ['-f'], 'xfsprogs', '83'),
    'F2FS': ('mkfs.f2fs', ['-f'], 'f2fs-tools', '83'),
}
def formatter(key, fmt):
    tool, args, package, ptype = FORMATS[fmt]
    for command in (tool, 'sfdisk', 'wipefs', 'udevadm', 'umount', 'blkid'):
        if not shutil.which(command): raise RuntimeError('Ferramenta ausente: '+command+'. Instale '+package+' e util-linux.')
    def run(cmd, **kw):
        r=subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, **kw)
        if r.returncode: raise RuntimeError(r.stdout.strip() or 'Falha: '+cmd[0])
        return r.stdout
    def check():
        d=selected(key)
        if not d or any(any(x.get('mountpoints') or []) for x in descendants(d)): raise RuntimeError('Dispositivo alterado ou em uso. Operação interrompida.')
        return d
    d=selected(key)
    if not d: raise RuntimeError('Dispositivo mudou ou não é seguro.')
    if int(d['size']) >= 2*1024**4: raise RuntimeError('Esta versão usa MBR e suporta dispositivos menores que 2 TiB.')
    emit('status','Desmontando o pendrive...')
    for x in reversed(list(descendants(d))):
        if any(x.get('mountpoints') or []): run(['umount','--',x['path']])
    d=check(); path=d['path']
    # Remove old signatures on existing partitions before rebuilding the table.
    for x in list(descendants(d))[1:]:
        check(); run(['wipefs','-a','--lock=yes','--',x['path']])
    check(); emit('status','Recriando a tabela de partições...')
    run(['wipefs','-a','--lock=yes','--',path]); check()
    run(['sfdisk','--lock=yes','--wipe','always','--wipe-partitions','always',path], input='label: dos\nunit: sectors\n\nstart=2048, type='+ptype+'\n')
    run(['udevadm','settle']); part=None
    for _ in range(30):
        d=check(); children=d.get('children',[])
        if len(children)==1 and children[0]['type']=='part': part=children[0]; break
        time.sleep(.2)
    if not part: raise RuntimeError('Não foi possível localizar a nova partição.')
    check(); emit('status','Formatando em '+fmt+'...')
    run([tool,*args,part['path']]); run(['udevadm','settle'])
    d=check(); children=d.get('children',[])
    if len(children)!=1 or children[0]['maj:min']!=part['maj:min']: raise RuntimeError('Partição alterada durante a operação.')
    actual=run(['blkid','-p','-s','TYPE','-o','value',part['path']]).strip()
    expected={'FAT32':'vfat','exFAT':'exfat','NTFS':'ntfs'}.get(fmt,fmt.lower())
    if actual!=expected: raise RuntimeError('Sistema de arquivos não confirmado: '+actual)
    emit('done','Formatação concluída e sistema de arquivos confirmado: '+fmt+'.')

if len(sys.argv)>1 and sys.argv[1]=='--format':
    try: formatter(json.loads(sys.argv[2]),sys.argv[3])
    except Exception as e: emit('error',str(e)); sys.exit(1)
    sys.exit(0)

if len(sys.argv)>1 and sys.argv[1]=='--write':
    try: writer(sys.argv[2],json.loads(sys.argv[3]))
    except Exception as e: emit('error',str(e)); sys.exit(1)
    sys.exit(0)

import tkinter as tk
from tkinter import ttk,filedialog,messagebox
root=tk.Tk(); root.title('Naldo USB Creator'); root.geometry('700x520'); root.minsize(580,520); root.configure(bg='#10232d')
style=ttk.Style(); style.theme_use('clam'); style.configure('TButton',padding=9,font=('Sans',11)); style.configure('TProgressbar',background='#27a879',troughcolor='#dce7e5'); style.configure('TCombobox',padding=6)
main=tk.Frame(root,bg='#10232d',padx=28,pady=12); main.pack(fill='both',expand=True)
def label(t,size=11,color='#d3e5e9'):
    return tk.Label(main,text=t,font=('Sans',size),fg=color,bg='#10232d',anchor='w',justify='left',wraplength=610)
label('NALDO  USB CREATOR',23,'white').pack(fill='x'); label('Gravador e formatador USB  •  versão 2.2 Beta').pack(fill='x',pady=(0,12))
iso=tk.StringVar(); choice=tk.StringVar(); status=tk.StringVar(value='Selecione uma ISO e um dispositivo USB.'); progress=tk.DoubleVar(); items=[]; busy=False; q=queue.Queue()
label('1. Selecione a imagem ISO',13,'white').pack(fill='x'); row=tk.Frame(main,bg='#10232d'); row.pack(fill='x',pady=(6,16)); entry=ttk.Entry(row,textvariable=iso); entry.pack(side='left',fill='x',expand=True)
ultima_pasta = Path.home() / 'Downloads'
def browse():
    global ultima_pasta
    if not ultima_pasta.is_dir(): ultima_pasta = Path.home()
    p = filedialog.askopenfilename(title='Selecionar imagem ISO ou IMG', initialdir=str(ultima_pasta), filetypes=[('Imagens ISO e IMG','*.iso *.ISO *.img *.IMG'),('Todos os arquivos','*')])
    if p:
        iso.set(p)
        ultima_pasta = Path(p).parent

browsebtn=ttk.Button(row,text='Procurar',command=browse); browsebtn.pack(side='left',padx=(8,0))
def download_iso():

    win=tk.Toplevel(root)
    win.title('Baixar ISO Linux')
    win.geometry('590x490')
    win.resizable(True, True)

    frame=ttk.Frame(win,padding=20)
    frame.pack(fill='both',expand=True)

    url=tk.StringVar()
    msg=tk.StringVar()
    pct=tk.DoubleVar()
    events=queue.Queue()
    cancel=threading.Event()
    active=False

    ttk.Label(frame,
        text='Cole o link direto da imagem ISO Linux',
        font=('Sans',14)).pack(anchor='w')

    field=ttk.Entry(frame,textvariable=url)
    field.pack(fill='x',pady=8)

    def colar_link():
        try:
            url.set(win.clipboard_get().strip())
        except tk.TclError:
            messagebox.showwarning(
                'Aviso','Copie um link primeiro.',
                parent=win)

    ttk.Button(frame,text='Colar link',
        command=colar_link).pack(fill='x',pady=5)

    ttk.Label(frame,
        text='Acelerador: conexões simultâneas'
        ).pack(anchor='w',pady=(8,0))

    connections=ttk.Combobox(frame,
        values=('1','2','4','8','16'),
        state='readonly')
    connections.set('8')
    connections.pack(fill='x',pady=5)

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
                if re.search(r'windows|win(?:10|11)(?:[_ .-]|$)', name, re.I): raise ValueError('Esta versão é destinada a ISOs Linux.')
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
                    try: os.link(tmp,dest); break
                    except FileExistsError: dest=folder/(Path(name).stem+f'-{i}.iso'); i+=1
                events.put(('done',(str(dest),system)))
        except Exception as e: events.put(('error',str(e)))
        finally:
            if tmp: tmp.unlink(missing_ok=True)
    def begin():
        nonlocal active
        if active: return
        link=url.get().strip()
        if not link: messagebox.showinfo('Link necessário','Cole o link direto HTTPS da imagem ISO.',parent=win); return
        active=True; cancel.clear(); pct.set(0); msg.set('Conectando ao servidor...'); go.config(state='disabled'); field.config(state='disabled'); connections.config(state='disabled'); stop.config(state='normal'); threading.Thread(target=task,args=(link,'ISO',int(connections.get())),daemon=True).start()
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
            active=False; go.config(state='normal'); field.config(state='normal'); connections.config(state='readonly'); stop.config(state='disabled')
            if k=='done':
                path,system=v; iso.set(path); pct.set(100); msg.set('Download concluído: '+Path(path).name)
                messagebox.showinfo('Download','ISO baixada e selecionada. Confira o SHA-256 oficial antes de gravar.',parent=win)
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
label('ATENÇÃO: todos os dados do dispositivo selecionado serão apagados.',11,'#ffcf80').pack(fill='x',pady=(5,15)); ttk.Progressbar(main,variable=progress,maximum=100).pack(fill='x'); tk.Label(main,textvariable=status,bg='#10232d',fg='white',wraplength=610,justify='left',anchor='w').pack(fill='x',pady=10)
def worker(path,key,fmt=None):
    try:
        p=subprocess.Popen(['pkexec','/usr/bin/python3',os.path.abspath(__file__)]+(['--format',json.dumps(key),fmt] if fmt else ['--write',path,json.dumps(key)]),stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True)
        terminal=False
        for line in p.stdout:
            try: kind,val=json.loads(line); q.put((kind,val)); terminal|=kind in ('done','error')
            except (ValueError,TypeError): pass
        code=p.wait()
        if not terminal: q.put(('error',f'Gravação não concluída (código {code}). Verifique a autorização administrativa.'))
    except Exception as e: q.put(('error',str(e)))
def start():
    global busy
    i=combo.current(); path=os.path.realpath(iso.get())
    if i<0 or i>=len(items) or not os.path.isfile(path): messagebox.showwarning('Seleção necessária','Escolha um arquivo e um dispositivo USB.'); return
    d=items[i]; key=identity(d)
    if os.path.getsize(path)>int(d['size']): messagebox.showerror('Espaço insuficiente','A imagem é maior que o dispositivo.'); return
    if re.search(r'windows|win(?:10|11)(?:[_ .-]|$)', Path(path).name, re.I):
        messagebox.showerror('ISO do Windows','Esta versão grava somente imagens Linux compatíveis com gravação direta.'); return
    if not messagebox.askyesno('Compatibilidade da imagem','Confirme que esta imagem é Linux e permite gravação direta. ISOs convencionais do Windows não são compatíveis.',default='no'): return
    if not messagebox.askyesno('CONFIRME A EXCLUSÃO',f"Apagar TODOS os dados de {combo.get()}?\n\nArquivo: {path}\n\nConfira se é o pendrive correto.",default='no'): return
    busy=True; progress.set(0); status.set('Solicitando autorização administrativa...'); startbtn.config(state='disabled'); formatbtn.config(state='disabled'); browsebtn.config(state='disabled'); downloadbtn.config(state='disabled'); refreshbtn.config(state='disabled'); combo.config(state='disabled'); entry.config(state='disabled'); threading.Thread(target=worker,args=(path,key),daemon=True).start()
startbtn=ttk.Button(main,text='INICIAR GRAVAÇÃO',command=start); startbtn.pack(fill='x',pady=2)
def format_dialog():
    global busy
    i=combo.current()
    if busy or not 0<=i<len(items):
        messagebox.showwarning('Seleção necessária','Escolha o dispositivo USB. Não é necessário selecionar ISO.'); return
    key=identity(items[i]); description=combo.get()
    win=tk.Toplevel(root); win.title('Formatar pendrive'); win.transient(root); win.grab_set()
    f=ttk.Frame(win,padding=20); f.pack(fill='both',expand=True)
    ttk.Label(f,text=description,wraplength=460).pack(fill='x')
    ttk.Label(f,text='Sistema de arquivos').pack(anchor='w',pady=(12,3))
    fs=ttk.Combobox(f,values=list(FORMATS),state='readonly'); fs.set('exFAT'); fs.pack(fill='x')
    ttk.Label(f,text='FAT32: ampla compatibilidade, limite de 4 GB por arquivo.\nexFAT: arquivos grandes, Windows e Linux.\nNTFS: Windows. EXT/Btrfs/XFS/F2FS: Linux.',wraplength=460).pack(fill='x',pady=10)
    def go():
        global busy
        fmt=fs.get(); tool,_,pkg,_=FORMATS[fmt]
        if not shutil.which(tool):
            messagebox.showerror('Ferramenta necessária','Instale pelo terminal: sudo apt install '+pkg,parent=win); return
        if not selected(key): messagebox.showerror('USB','Dispositivo alterado.',parent=win); return
        if not messagebox.askyesno('APAGAR TODOS OS DADOS?',description+'\n\nFormatar em '+fmt+'? Todas as partições e arquivos serão apagados.',default='no',parent=win): return
        win.destroy(); busy=True; progress.set(0); status.set('Solicitando autorização para formatar...')
        for button in (startbtn,formatbtn,browsebtn,downloadbtn,refreshbtn,combo,entry): button.config(state='disabled')
        threading.Thread(target=worker,args=(None,key,fmt),daemon=True).start()
    ttk.Button(f,text='FORMATAR PENDRIVE',command=go).pack(fill='x',pady=5)
    ttk.Button(f,text='Cancelar',command=win.destroy).pack(fill='x')
formatbtn=ttk.Button(main,text='FORMATAR PENDRIVE (SEM ISO)',command=format_dialog); formatbtn.pack(fill='x',pady=2)
style.configure('Compact.TButton', padding=(6,3), font=('Sans',10))
startbtn.configure(style='Compact.TButton')
formatbtn.configure(style='Compact.TButton')
label('Desenvolvido por Naldo Silva © 2026 — Todos os direitos reservados.',9).pack(fill='x',pady=(4,0))
def poll():
    global busy
    while not q.empty():
        k,v=q.get()
        if k=='progress': progress.set(v); status.set(('Gravando' if v<75 else 'Verificando')+f' — {v:.1f}%')
        elif k=='status': status.set(v)
        else:
            busy=False; progress.set(100 if k=='done' else 0); status.set(v); startbtn.config(state='normal'); formatbtn.config(state='normal'); browsebtn.config(state='normal'); downloadbtn.config(state='normal'); refreshbtn.config(state='normal'); combo.config(state='readonly'); entry.config(state='normal'); (messagebox.showinfo if k=='done' else messagebox.showerror)('Naldo USB Creator',v)
    root.after(150,poll)
def close():
    if busy: messagebox.showwarning('Gravação em andamento','Não feche o programa durante a gravação.')
    else: root.destroy()
def auto():
    if not busy: refresh()
    root.after(3500,auto)

def donate_pix():
    win = tk.Toplevel(root)
    win.title("Apoie este projeto")
    win.geometry("440x550")
    win.configure(bg="#111827")
    win.resizable(False, False)

    key = 'ebbd9a11-7173-408f-901e-5b467f0c8412'
    pix = '00020126580014br.gov.bcb.pix0136ebbd9a11-7173-408f-901e-5b467f0c84125204000053039865802BR5918JOSINALDO DA SILVA6015FRANCO DA ROCHA62070503***63049F45'

    def copy(value):
        win.clipboard_clear()
        win.clipboard_append(value)
        win.update()
        status.config(text="Copiado com sucesso!")

    tk.Label(win, text="Apoie este projeto",
        font=("Sans", 21, "bold"),
        bg="#111827", fg="#34d399").pack(pady=15)

    tk.Label(win,
        text="Gostou do Naldo USB Creator?\n"
             "Apoie o desenvolvimento com\n"
             "uma doacao de qualquer valor.",
        font=("Sans", 12),
        bg="#111827", fg="white").pack(pady=8)

    try:
        import qrcode
        qr = qrcode.QRCode(box_size=4, border=4)
        qr.add_data(pix)
        qr.make(fit=True)
        matrix = qr.get_matrix()
        size = len(matrix) * 4
        img = tk.PhotoImage(width=size, height=size)
        img.put("white", to=(0, 0, size, size))

        for y, line in enumerate(matrix):
            for x, dark in enumerate(line):
                if dark:
                    img.put("black", to=(
                        x*4, y*4, x*4+4, y*4+4))

        picture = tk.Label(win, image=img,
                           bg="#111827")
        picture.image = img
        picture.pack(pady=8)
    except Exception:
        tk.Label(win, text="Doacao via Pix",
            bg="#111827", fg="white").pack()

    tk.Label(win, text="Josinaldo da Silva",
        bg="#111827", fg="white",
        font=("Sans", 12, "bold")).pack(pady=4)

    ttk.Button(win, text="Copiar chave Pix",
        command=lambda: copy(key)).pack(
        fill="x", padx=30, pady=4)

    ttk.Button(win, text="Pix Copia e Cola",
        command=lambda: copy(pix)).pack(
        fill="x", padx=30, pady=4)

    status = tk.Label(win,
        text="Obrigado pelo seu apoio!",
        bg="#111827", fg="#34d399")
    status.pack(pady=8)

    ttk.Button(win, text="Fechar",
        command=win.destroy).pack()

    def _naldo_adicionar_suporte(janela):
        import tkinter as tk
        from tkinter import ttk, messagebox
        import webbrowser
        import urllib.parse
        import platform

        email = "josinaldosilva178@gmail.com"

        if getattr(janela, "_naldo_suporte", False):
            return

        filhos = janela.winfo_children()

        if any(c.winfo_manager() == "grid" for c in filhos):
            messagebox.showwarning(
                "Suporte", "Layout precisa de ajuste individual.",
                parent=janela
            )
            return

        janela._naldo_suporte = True
        fundo = janela.cget("bg")
        verde = "#39d3ae"

        fechar = next(
            (c for c in filhos
             if isinstance(c, (tk.Button, ttk.Button))
             and str(c.cget("text")).lower().strip() == "fechar"
             and c.winfo_manager() == "pack"),
            None
        )

        painel = tk.Frame(janela, bg=fundo)

        opcoes = dict(fill="x", padx=28, pady=6)

        if fechar is not None:
            opcoes["before"] = fechar

        painel.pack(**opcoes)

        tk.Frame(
            painel, bg="#394b58", height=1
        ).pack(fill="x", pady=5)

        tk.Label(
            painel, text="Suporte e melhorias",
            font=("Sans", 15, "bold"),
            bg=fundo, fg=verde
        ).pack(pady=4)

        tk.Label(
            painel,
            text="Encontrou algum erro ou tem uma sugestão?\n"
                 "Ajude a melhorar nossos aplicativos.",
            bg=fundo, fg="white",
            font=("Sans", 10),
            wraplength=350
        ).pack(pady=4)

        tk.Label(
            painel, text=email,
            bg=fundo, fg="#8dd9ff",
            font=("Sans", 10, "bold")
        ).pack(pady=4)

        def copiar():
            janela.clipboard_clear()
            janela.clipboard_append(email)
            janela.update_idletasks()
            aviso.config(text="E-mail copiado!")

        def enviar():
            assunto = "Suporte - " + 'Naldo USB Creator' + " " + '2.2 Beta'

            corpo = (
                "Olá, Naldo!\n\n"
                "Aplicativo: " + 'Naldo USB Creator' + "\n"
                "Versão: " + '2.2 Beta' + "\n"
                "Sistema: " + platform.system() + "\n\n"
                "Descrição do erro:\n\n"
                "Sugestão de melhoria:\n\n"
            )

            link = "mailto:" + email + "?" + urllib.parse.urlencode(
                {"subject": assunto, "body": corpo},
                quote_via=urllib.parse.quote
            )

            if not webbrowser.open(link):
                messagebox.showinfo(
                    "Contato", email, parent=janela
                )

        tk.Button(
            painel, text="Copiar e-mail",
            command=copiar, bg="#dadbd5",
            fg="#161616", font=("Sans", 10, "bold"),
            cursor="hand2"
        ).pack(fill="x", pady=3, ipady=4)

        tk.Button(
            painel, text="Relatar erros ou sugerir melhorias",
            command=enviar, bg="#dadbd5",
            fg="#161616", font=("Sans", 10, "bold"),
            cursor="hand2"
        ).pack(fill="x", pady=3, ipady=4)

        aviso = tk.Label(
            painel, text="Sua opinião é importante!",
            bg=fundo, fg=verde, font=("Sans", 9)
        )
        aviso.pack(pady=4)

        janela.update_idletasks()
        largura = max(janela.winfo_width(), janela.winfo_reqwidth())
        altura = max(janela.winfo_height(), janela.winfo_reqheight())
        janela.geometry(f"{largura}x{altura}")

    _naldo_adicionar_suporte(win)




donation_btn = tk.Button(
    root, text="♥",
    command=donate_pix,
    font=("Sans", 16, "bold"),
    bg="#263d49", fg="#ff5555",
    relief="flat", bd=0,
    cursor="hand2"
)
donation_btn.place(
    relx=1.0, x=-20, y=25,
    anchor="ne", width=32, height=32
)
donation_btn.lift()


def menu_contexto_naldo(event):
    campo = event.widget
    campo.focus_set()

    menu = tk.Menu(campo, tearoff=0)

    menu.add_command(
        label="Recortar",
        command=lambda: campo.event_generate("<<Cut>>")
    )
    menu.add_command(
        label="Copiar",
        command=lambda: campo.event_generate("<<Copy>>")
    )
    menu.add_command(
        label="Colar",
        command=lambda: campo.event_generate("<<Paste>>")
    )
    menu.add_separator()
    menu.add_command(
        label="Selecionar tudo",
        command=lambda: campo.select_range(0, "end")
    )

    try:
        menu.tk_popup(event.x_root, event.y_root)
    finally:
        menu.grab_release()

    return "break"

root.bind_class("Entry", "<Button-3>", menu_contexto_naldo)
root.bind_class("TEntry", "<Button-3>", menu_contexto_naldo)
root.bind_class("TCombobox", "<Button-3>", menu_contexto_naldo)

root.protocol('WM_DELETE_WINDOW',close); refresh(); root.after(150,poll); root.after(3500,auto); root.mainloop()
