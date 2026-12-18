# Releasing a new version

One time setup
1. Make a GitHub account and a PUBLIC repository, named PoseAssistant.
   Public is what keeps the build free and lets the program see new releases.
2. Open osprey_aero/version.py and set REPO to "Wasabi1113/PoseAssistant".
3. Put this whole folder in the repository and push it.

Every release
1. Change the program and push it.
2. On GitHub: Releases, Draft a new release, type a new tag such as v1.1.0, Publish.
   (Or from a terminal:  git tag v1.1.0  then  git push origin v1.1.0 )
3. Wait about 5 minutes. GitHub builds Osprey-Pose-Assistant-Setup.exe and attaches it.

Everybody who already has the program sees "Version 1.1.0 is ready" with
Update now and Later. New people download Osprey-Pose-Assistant-Setup.exe from
the Releases page.

Notes
- Tags must look like v1.2.3. The tag sets the version number.
- Windows shows a blue SmartScreen box the first time because the installer is
  not signed. More info, then Run anyway. Signing costs money, so it is skipped.
- Settings and saved poses are kept in your user folder, so updates never touch them.
- To build on your own PC instead: install Inno Setup, then run
  ISCC.exe /DAppVersion=1.0.0 installer\osprey.iss
