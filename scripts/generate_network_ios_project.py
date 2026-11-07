"""Generate the checked-in dependency-free Xcode project deterministically."""
from pathlib import Path
import hashlib
import json
import plistlib

ROOT = Path(__file__).resolve().parents[1]/'ios/CampusNetCompanion'
def uid(value): return hashlib.sha256(value.encode()).hexdigest()[:24].upper()
def quote(value): return json.dumps(str(value),ensure_ascii=False)
objects={}
def add(identity,isa,**fields):
    key=uid(identity);objects[key]=dict(isa=isa,**fields);return key
class Ref(str): pass
def ref(value):return Ref(uid(value))
def encode(value):
    if isinstance(value,Ref):return value
    if isinstance(value,dict):return '{ '+''.join(f'{quote(k)} = {encode(v)}; ' for k,v in value.items())+'}'
    if isinstance(value,list):return '('+','.join(encode(v) for v in value)+')'
    return quote(value)
source=[];test=[];files=[]
for path in sorted([*ROOT.glob('App/*.swift'),*ROOT.glob('Shared/*.swift'),*ROOT.glob('Tests/*.swift')]):
    name=path.relative_to(ROOT).as_posix();files.append(ref(name))
    add(name,'PBXFileReference',lastKnownFileType='sourcecode.swift',path=name,sourceTree='<group>')
    build='build:'+name;add(build,'PBXBuildFile',fileRef=ref(name))
    (test if name.startswith('Tests/') else source).append(ref(build))
for name,kind in [('CampusNetCompanion.app','wrapper.application'),('CampusNetCompanionTests.xctest','wrapper.cfbundle')]:
    add(name,'PBXFileReference',explicitFileType=kind,path=name,sourceTree='BUILT_PRODUCTS_DIR',includeInIndex='0')
add('products','PBXGroup',children=[ref('CampusNetCompanion.app'),ref('CampusNetCompanionTests.xctest')],name='Products',sourceTree='<group>')
add('assets','PBXFileReference',lastKnownFileType='folder.assetcatalog',path='Resources/Assets.xcassets',sourceTree='<group>')
add('assetsbuild','PBXBuildFile',fileRef=ref('assets'))
add('notices','PBXFileReference',lastKnownFileType='text',path='Resources/ThirdPartyNotices.txt',sourceTree='<group>')
add('noticesbuild','PBXBuildFile',fileRef=ref('notices'))
add('main','PBXGroup',children=files+[ref('assets'),ref('notices'),ref('products')],sourceTree='<group>')
for target,sources in [('app',source),('test',test)]:
    add(target+'sources','PBXSourcesBuildPhase',buildActionMask='2147483647',files=sources,runOnlyForDeploymentPostprocessing='0')
    add(target+'frameworks','PBXFrameworksBuildPhase',buildActionMask='2147483647',files=[],runOnlyForDeploymentPostprocessing='0')
    add(target+'resources','PBXResourcesBuildPhase',buildActionMask='2147483647',files=[ref('assetsbuild'),ref('noticesbuild')] if target=='app' else [],runOnlyForDeploymentPostprocessing='0')
base={'SDKROOT':'iphoneos','IPHONEOS_DEPLOYMENT_TARGET':'17.0','SWIFT_VERSION':'5.0','CLANG_ENABLE_MODULES':'YES',
      'CODE_SIGN_STYLE':'Automatic','TARGETED_DEVICE_FAMILY':'1,2','ENABLE_USER_SCRIPT_SANDBOXING':'YES'}
app={'ASSETCATALOG_COMPILER_APPICON_NAME':'AppIcon','PRODUCT_NAME':'$(TARGET_NAME)','PRODUCT_BUNDLE_IDENTIFIER':'com.campusnettools.companion','INFOPLIST_FILE':'Resources/App-Info.plist',
     'CODE_SIGN_ENTITLEMENTS':'Resources/App.entitlements','MARKETING_VERSION':'1.1.0','CURRENT_PROJECT_VERSION':'4',
     'LD_RUNPATH_SEARCH_PATHS':['$(inherited)','@executable_path/Frameworks']}
tests={'PRODUCT_NAME':'$(TARGET_NAME)','PRODUCT_BUNDLE_IDENTIFIER':'com.campusnettools.companion.tests','GENERATE_INFOPLIST_FILE':'YES',
       'TEST_HOST':'$(BUILT_PRODUCTS_DIR)/CampusNetCompanion.app/$(BUNDLE_EXECUTABLE_FOLDER_PATH)/CampusNetCompanion',
       'BUNDLE_LOADER':'$(TEST_HOST)'}
for owner,settings in [('project',base),('app',app),('test',tests)]:
    for config in ['Debug','Release']:
        cfg=dict(settings)
        if owner=='project':cfg.update(SWIFT_OPTIMIZATION_LEVEL='-Onone' if config=='Debug' else '-O',ENABLE_TESTABILITY='YES' if config=='Debug' else 'NO',DEBUG_INFORMATION_FORMAT='dwarf-with-dsym')
        add(owner+config,'XCBuildConfiguration',name=config,buildSettings=cfg)
    add(owner+'configs','XCConfigurationList',buildConfigurations=[ref(owner+'Debug'),ref(owner+'Release')],defaultConfigurationIsVisible='0',defaultConfigurationName='Release')
add('proxy','PBXContainerItemProxy',containerPortal=ref('project'),proxyType='1',remoteGlobalIDString=ref('app'),remoteInfo='CampusNetCompanion')
add('dependency','PBXTargetDependency',target=ref('app'),targetProxy=ref('proxy'))
for target,name,product in [('app','CampusNetCompanion','com.apple.product-type.application'),('test','CampusNetCompanionTests','com.apple.product-type.bundle.unit-test')]:
    add(target,'PBXNativeTarget',name=name,productName=name,buildConfigurationList=ref(target+'configs'),buildPhases=[ref(target+'sources'),ref(target+'frameworks'),ref(target+'resources')],buildRules=[],dependencies=[ref('dependency')] if target=='test' else [],productReference=ref(name+('.app' if target=='app' else '.xctest')),productType=product)
add('project','PBXProject',attributes={'LastUpgradeCheck':'1600','TargetAttributes':{uid('app'):{'CreatedOnToolsVersion':'16.0'}}},buildConfigurationList=ref('projectconfigs'),compatibilityVersion='Xcode 14.0',developmentRegion='zh-Hans',knownRegions=['zh-Hans','en','Base'],mainGroup=ref('main'),productRefGroup=ref('products'),projectDirPath='',projectRoot='',targets=[ref('app'),ref('test')])
project=ROOT/'CampusNetCompanion.xcodeproj';project.mkdir(exist_ok=True)
project.joinpath('project.pbxproj').write_text('// !$*UTF8*$!\n'+encode({'archiveVersion':'1','classes':{},'objectVersion':'56','objects':objects,'rootObject':ref('project')})+'\n')
schemes=project/'xcshareddata/xcschemes';schemes.mkdir(parents=True,exist_ok=True)
def buildable(target,name):return f'<BuildableReference BuildableIdentifier="primary" BlueprintIdentifier="{uid(target)}" BuildableName="{name}" BlueprintName="{name.split(".")[0]}" ReferencedContainer="container:CampusNetCompanion.xcodeproj"/>'
scheme=f'''<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion="1600" version="1.3"><BuildAction parallelizeBuildables="YES" buildImplicitDependencies="YES"><BuildActionEntries><BuildActionEntry buildForTesting="YES" buildForRunning="YES" buildForProfiling="YES" buildForArchiving="YES" buildForAnalyzing="YES">{buildable('app','CampusNetCompanion.app')}</BuildActionEntry></BuildActionEntries></BuildAction><TestAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv="YES"><Testables><TestableReference skipped="NO">{buildable('test','CampusNetCompanionTests.xctest')}</TestableReference></Testables></TestAction><LaunchAction buildConfiguration="Debug" selectedDebuggerIdentifier="Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier="Xcode.IDEFoundation.Launcher.LLDB" launchStyle="0" useCustomWorkingDirectory="NO" ignoresPersistentStateOnLaunch="NO" debugDocumentVersioning="YES" debugServiceExtension="internal" allowLocationSimulation="YES"><BuildableProductRunnable runnableDebuggingMode="0">{buildable('app','CampusNetCompanion.app')}</BuildableProductRunnable></LaunchAction><ProfileAction buildConfiguration="Release" shouldUseLaunchSchemeArgsEnv="YES" savedToolIdentifier="" useCustomWorkingDirectory="NO" debugDocumentVersioning="YES"><BuildableProductRunnable runnableDebuggingMode="0">{buildable('app','CampusNetCompanion.app')}</BuildableProductRunnable></ProfileAction><AnalyzeAction buildConfiguration="Debug"/><ArchiveAction buildConfiguration="Release" revealArchiveInOrganizer="YES"/></Scheme>'''
schemes.joinpath('CampusNetCompanion.xcscheme').write_text(scheme)
info=ROOT/'Resources/App-Info.plist'
data=plistlib.loads(info.read_bytes());data.update(CFBundleDisplayName='个人网络助手',CFBundleShortVersionString='1.1.0',CFBundleVersion='4',UILaunchScreen={},UISupportedInterfaceOrientations=['UIInterfaceOrientationPortrait','UIInterfaceOrientationLandscapeLeft','UIInterfaceOrientationLandscapeRight'])
info.write_bytes(plistlib.dumps(data))
