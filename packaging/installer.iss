#ifndef Version
  #error Version must be supplied with /DVersion
#endif
#ifndef StageDir
  #error StageDir must be supplied with /DStageDir
#endif

[Setup]
AppId={{38F08D10-623E-4778-8D5C-46F2A9108951}
AppName=Trace Voice Cloner
AppVersion={#Version}
DefaultDirName={localappdata}\Programs\Trace Voice Cloner
DefaultGroupName=Trace Voice Cloner
AllowNoIcons=yes
PrivilegesRequired=lowest
SetupArchitecture=x64
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
AppMutex=Local\TraceVoiceCloner.Instance
Compression=lzma2/ultra64
SolidCompression=yes
LZMADictionarySize=524288
LZMANumFastBytes=273
LZMAUseSeparateProcess=yes
ExtraDiskSpaceRequired=6000000000
OutputDir=..\build
OutputBaseFilename=TraceVoiceCloner-Setup-{#Version}
CreateUninstallRegKey=not IsTestMode
UpdateUninstallLogAppName=no
RestartIfNeededByRun=no

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "install-state.json,install-complete.marker"; Flags: ignoreversion recursesubdirs createallsubdirs

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop shortcut"; GroupDescription: "Shortcuts:"

[Icons]
Name: "{autodesktop}\Trace Voice Cloner"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I -X utf8 -m trace_vc"; WorkingDir: "{app}"; Tasks: desktopicon; Check: not IsTestMode
Name: "{group}\Trace Voice Cloner"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-I -X utf8 -m trace_vc"; WorkingDir: "{app}"; Check: not IsTestMode
Name: "{group}\Trace Voice Cloner - Diagnostics"; Filename: "{app}\runtime\python.exe"; Parameters: "-I -m trace_vc --doctor --save"; WorkingDir: "{app}"; Check: not IsTestMode

[InstallDelete]
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\models"

[UninstallDelete]
Type: filesandordirs; Name: "{app}\runtime"

[Code]
const
  CableURL = 'https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack46.zip';
  CableHash = 'bc44e8974191a5a2427d6c979e2dab08dbb09925f3f435dfa2f0ba3e45b6eb90';
  CableZip = 'VBCABLE_Driver_Pack46.zip';
var
  CablePage: TInputOptionWizardPage;
  OwnedCable, RepairNeeded, KeepData, RemoveFailed, DryRunVerified: Boolean;
  CableExit: Integer;

function HasOption(const Name: String): Boolean;
var I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/' + Name + '=1') = 0 then Result := True;
end;

function IsTestMode: Boolean;
begin
  Result := HasOption('TESTMODE');
end;

function CablePresent: Boolean;
var Code: Integer;
begin
  Result := Exec(ExpandConstant('{app}\runtime\python.exe'), '-I -m trace_vc.tools.has_cable', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0);
end;

function QuotePS(const S: String): String;
var Escaped: String;
begin
  Escaped := S;
  StringChangeEx(Escaped, '''', '''''', True);
  Result := '''' + Escaped + '''';
end;

function VerifiedSetup(const ZipPath: String): String;
var Code: Integer; Command, Folder, SetupPath: String;
begin
  Result := '';
  if not FileExists(ZipPath) then exit;
  if CompareText(GetSHA256OfFile(ZipPath), CableHash) <> 0 then exit;
  Folder := ExpandConstant('{tmp}\vbcable');
  SetupPath := Folder + '\VBCABLE_Setup_x64.exe';
  Command := '$ErrorActionPreference=''Stop''; Expand-Archive -LiteralPath ' + QuotePS(ZipPath) +
    ' -DestinationPath ' + QuotePS(Folder) + ' -Force; $s=Get-AuthenticodeSignature -LiteralPath ' + QuotePS(SetupPath) +
    '; if ($s.Status -ne ''Valid'' -or $s.SignerCertificate.Subject -notmatch ''BUREL VINCENT'') { exit 1 }';
  if Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "' + Command + '"', '', SW_HIDE, ewWaitUntilTerminated, Code) and (Code = 0) then
    Result := SetupPath;
end;

procedure InitializeWizard;
begin
  CableExit := -1;
  CablePage := CreateInputOptionPage(wpSelectDir, 'Virtual microphone', 'VB-Cable is required',
    'If VB-Cable is missing, Setup can download and verify the official VB-Audio package and open its installer. You will need to approve elevation and select Install Driver.', False, False);
  CablePage.Add('Install VB-Cable if it is missing');
  CablePage.Values[0] := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var State: AnsiString;
begin
  Result := '';
  if LoadStringFromFile(ExpandConstant('{app}\install-state.json'), State) then
    OwnedCable := Pos('"vbcable_installed_by_us": true', String(State)) > 0;
  if FileExists(ExpandConstant('{app}\install-complete.marker')) and
    not DeleteFile(ExpandConstant('{app}\install-complete.marker')) then
    Result := 'Could not remove the old installation marker.';
end;

procedure CurStepChanged(CurStep: TSetupStep);
var ZipPath, SetupPath, State, TestState, VerifiedState: String; Code: Integer; Missing, DryRun: Boolean;
begin
  if CurStep <> ssPostInstall then exit;
  Missing := not CablePresent;
  DryRun := HasOption('VBCABLEDRYRUN');
  RepairNeeded := Missing;
  if DryRun or (Missing and CablePage.Values[0] and not IsTestMode) then begin
    try
      DownloadTemporaryFile(CableURL, CableZip, CableHash, nil);
      SetupPath := VerifiedSetup(ExpandConstant('{tmp}\' + CableZip));
      if SetupPath = '' then RaiseException('VB-Cable signature verification failed');
      if DryRun then DryRunVerified := True
      else begin
        ZipPath := ExpandConstant('{app}\redist\vbcable\' + CableZip);
        if not ForceDirectories(ExtractFileDir(ZipPath)) then RaiseException('Cannot create VB-Cable folder');
        if not FileCopy(ExpandConstant('{tmp}\' + CableZip), ZipPath, False) then RaiseException('Cannot retain VB-Cable package');
        if not IsTestMode then begin
          MsgBox('Select Install Driver in the VB-Audio setup window.', mbInformation, MB_OK);
          if ShellExec('runas', SetupPath, '', ExtractFileDir(SetupPath), SW_SHOWNORMAL, ewWaitUntilTerminated, Code) then begin
            CableExit := Code;
            if (Code = 0) and CablePresent then begin OwnedCable := True; RepairNeeded := False; end;
          end;
        end;
      end;
    except
      Log('VB-Cable setup failed: ' + GetExceptionMessage);
    end;
  end;
  if OwnedCable then State := 'true' else State := 'false';
  if IsTestMode then TestState := 'true' else TestState := 'false';
  if DryRunVerified then VerifiedState := 'true' else VerifiedState := 'false';
  State := '{"version": "{#Version}", "vbcable_installed_by_us": ' + State + ', "test_mode": ' + TestState + ', "vbcable_dry_run_verified": ' + VerifiedState + ', "setup_exit_code": ' + IntToStr(CableExit) + '}';
  if not SaveStringToFile(ExpandConstant('{app}\install-state.json'), State, False) then RaiseException('Cannot write install state');
  if not SaveStringToFile(ExpandConstant('{app}\install-complete.marker'), '', False) then RaiseException('Cannot write installation marker');
  if RepairNeeded then WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + 'VB-Cable is missing or needs repair. Run Setup again to install it.';
end;

function ChooseKeepData: Boolean;
var Form: TSetupForm; Check: TNewCheckBox; ConfirmButton, CancelButton: TNewButton;
begin
  Form := CreateCustomForm(360, 120, False, False);
  try
    Form.Caption := 'Uninstall Trace Voice Cloner';
    Check := TNewCheckBox.Create(Form);
    Check.Parent := Form;
    Check.Left := ScaleX(16);
    Check.Top := ScaleY(16);
    Check.Width := ScaleX(328);
    Check.Height := ScaleY(24);
    Check.Caption := 'Keep my voices and settings';
    Check.Checked := False;
    ConfirmButton := TNewButton.Create(Form);
    ConfirmButton.Parent := Form;
    ConfirmButton.Left := ScaleX(168);
    ConfirmButton.Top := ScaleY(72);
    ConfirmButton.Width := ScaleX(80);
    ConfirmButton.Height := ScaleY(25);
    ConfirmButton.Caption := 'Uninstall';
    ConfirmButton.ModalResult := mrOk;
    CancelButton := TNewButton.Create(Form);
    CancelButton.Parent := Form;
    CancelButton.Left := ScaleX(264);
    CancelButton.Top := ScaleY(72);
    CancelButton.Width := ScaleX(80);
    CancelButton.Height := ScaleY(25);
    CancelButton.Caption := 'Cancel';
    CancelButton.ModalResult := mrCancel;
    CancelButton.Cancel := True;
    Result := Form.ShowModal = mrOk;
    if Result then KeepData := Check.Checked;
  finally
    Form.Free;
  end;
end;

function InitializeUninstall: Boolean;
var State: AnsiString; SetupPath: String; Code: Integer;
begin
  Result := True;
  KeepData := HasOption('KEEPDATA');
  if not UninstallSilent then begin
    Result := ChooseKeepData;
    if not Result then exit;
  end;
  if LoadStringFromFile(ExpandConstant('{app}\install-state.json'), State) and
    (Pos('"vbcable_installed_by_us": true', String(State)) > 0) and
    (Pos('"test_mode": true', String(State)) = 0) and not HasOption('TESTMODE') then begin
    SetupPath := VerifiedSetup(ExpandConstant('{app}\redist\vbcable\' + CableZip));
    MsgBox('Select Remove Driver in the VB-Audio setup window.', mbInformation, MB_OK);
    if (SetupPath = '') or not ShellExec('runas', SetupPath, '', ExtractFileDir(SetupPath), SW_SHOWNORMAL, ewWaitUntilTerminated, Code) or (Code <> 0) then
    begin
      RemoveFailed := True;
      MsgBox('VB-Cable removal did not complete successfully. The package will be kept for manual removal.', mbInformation, MB_OK);
    end
    else
      MsgBox('If you selected Remove Driver, reboot Windows to finish removal.', mbInformation, MB_OK);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then begin
    if not KeepData then DelTree(ExpandConstant('{app}\data'), True, True, True);
    DelTree(ExpandConstant('{app}\cache'), True, True, True);
    if not RemoveFailed then DelTree(ExpandConstant('{app}\redist\vbcable'), True, True, True);
    DeleteFile(ExpandConstant('{app}\install-state.json'));
    DeleteFile(ExpandConstant('{app}\install-complete.marker'));
  end;
end;

