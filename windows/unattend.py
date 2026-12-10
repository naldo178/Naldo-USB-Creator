import xml.etree.ElementTree as E
import re
NS='urn:schemas-microsoft-com:unattend'; WCM='http://schemas.microsoft.com/WMIConfig/2002/State'
E.register_namespace('',NS); E.register_namespace('wcm',WCM)
OPTIONS=[('tpm','Ignorar TPM 2.0'),('secure','Ignorar requisito de Secure Boot'),('ram','Ignorar requisito de 4 GB de RAM'),('hardware','Ignorar verificações conhecidas de TPM, Secure Boot e RAM'),('online','Ocultar exigência de conta Microsoft'),('offline','Tentar configuração sem internet'),('local','Criar conta local (administrador)'),('privacy','Pular configuração expressa de privacidade'),('bitlocker','Desativar criptografia automática do dispositivo'),('locale','Configurar português do Brasil')]
def generate(options, username='Naldo'):
    if options.get('local') and (not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9 _-]{0,19}',username) or username.lower() in {'administrator','administrador','guest','convidado','defaultaccount','wdagutilityaccount','system','none'} or username.endswith(' ')):
        raise ValueError('Nome de usuário inválido ou reservado.')
    def add(parent,tag,value=None,attrs=None):
        x=E.SubElement(parent,'{'+NS+'}'+tag,attrs or {}); x.text=value; return x
    root=E.Element('{'+NS+'}unattend'); passes={}
    def component(stage,name):
        if stage not in passes: passes[stage]=add(root,'settings',attrs={'pass':stage})
        return add(passes[stage],'component',attrs={'name':name,'processorArchitecture':'amd64','publicKeyToken':'31bf3856ad364e35','language':'neutral','versionScope':'nonSxS'})
    def commands(parent,tag,cmds,path='Path'):
        for i,cmd in enumerate(cmds,1):
            c=add(parent,tag,attrs={'{'+WCM+'}action':'add'}); add(c,'Order',str(i)); add(c,path,cmd)
    if options.get('locale'):
        c=component('windowsPE','Microsoft-Windows-International-Core-WinPE'); add(add(c,'SetupUILanguage'),'UILanguage','pt-BR')
        for tag,val in [('InputLocale','0416:00010416'),('SystemLocale','pt-BR'),('UILanguage','pt-BR'),('UserLocale','pt-BR')]: add(c,tag,val)
    keys=[k for opt,k in [('tpm','BypassTPMCheck'),('secure','BypassSecureBootCheck'),('ram','BypassRAMCheck')] if options.get(opt) or options.get('hardware')]
    if keys:
        c=component('windowsPE','Microsoft-Windows-Setup'); commands(add(c,'RunSynchronous'),'RunSynchronousCommand',[f'reg.exe add HKLM\\SYSTEM\\Setup\\LabConfig /v {k} /t REG_DWORD /d 1 /f' for k in keys])
    if options.get('offline'):
        c=component('specialize','Microsoft-Windows-Deployment'); commands(add(c,'RunSynchronous'),'RunSynchronousCommand',[r'reg.exe add HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\OOBE /v BypassNRO /t REG_DWORD /d 1 /f'])
    if options.get('bitlocker'):
        add(component('specialize','Microsoft-Windows-SecureStartup-FilterDriver'),'PreventDeviceEncryption','true')
    if options.get('locale'):
        c=component('oobeSystem','Microsoft-Windows-International-Core')
        for tag,val in [('InputLocale','0416:00010416'),('SystemLocale','pt-BR'),('UILanguage','pt-BR'),('UserLocale','pt-BR')]: add(c,tag,val)
    if any(options.get(k) for k in ('online','offline','local','privacy')):
        c=component('oobeSystem','Microsoft-Windows-Shell-Setup'); o=add(c,'OOBE')
        if options.get('online'): add(o,'HideOnlineAccountScreens','true')
        if options.get('offline'): add(o,'HideWirelessSetupInOOBE','true')
        if options.get('privacy'): add(o,'ProtectYourPC','3')
        if options.get('local'):
            a=add(add(add(c,'UserAccounts'),'LocalAccounts'),'LocalAccount',attrs={'{'+WCM+'}action':'add'}); add(a,'Name',username); add(a,'DisplayName',username); add(a,'Group','Administrators')
    E.indent(root); return E.tostring(root,encoding='utf-8',xml_declaration=True)
