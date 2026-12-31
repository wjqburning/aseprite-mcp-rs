//! Windows host integration. Keep native handles out of the MCP and Lua protocols.
use crate::writes::{Identity, Stamp};
use anyhow::{Context, Result, ensure};
use std::{
    env,
    fs::File,
    io,
    os::windows::{
        ffi::OsStrExt,
        fs::OpenOptionsExt,
        io::{AsRawHandle, FromRawHandle, OwnedHandle},
    },
    path::{Component, Path, PathBuf, Prefix},
    ptr::null_mut,
};
use windows_sys::Win32::{
    Foundation::{HANDLE, LocalFree},
    Globalization::{CSTR_EQUAL, CompareStringOrdinal},
    Security::{Authorization::*, *},
    Storage::FileSystem::*,
    System::{
        SystemServices::ACCESS_ALLOWED_ACE_TYPE,
        Threading::{GetCurrentProcess, OpenProcessToken},
    },
};

pub fn candidates(home: &Path) -> Vec<PathBuf> {
    let mut paths = Vec::new();
    for key in ["ProgramFiles", "ProgramFiles(x86)"] {
        if let Some(root) = env::var_os(key)
            .map(PathBuf::from)
            .filter(|p| p.is_absolute())
        {
            paths.push(root.join(r"Aseprite\Aseprite.exe"));
            paths.push(root.join(r"Steam\steamapps\common\Aseprite\Aseprite.exe"));
        }
    }
    paths.push(home.join(r"AppData\Local\Programs\Aseprite\Aseprite.exe"));
    paths.push("Aseprite.exe".into());
    paths
}

// The editor accepts ordinary drive paths. canonicalize() produces extended
// paths, where dot components and forward slashes have different semantics.
pub fn editor_path(dir: &Path) -> Result<PathBuf> {
    let s = dir.to_str().context("invalid Windows directory")?;
    let plain = PathBuf::from(s.strip_prefix(r"\\?\").unwrap_or(s));
    check_path(&plain)?;
    Ok(plain)
}

pub fn check_path(path: &Path) -> Result<()> {
    let mut parts = path.components();
    ensure!(
        path.is_absolute()
            && matches!(parts.next(), Some(Component::Prefix(p)) if matches!(p.kind(), Prefix::Disk(_))),
        "Use an absolute local drive path for Windows output"
    );
    for part in parts {
        let Component::Normal(name) = part else {
            continue;
        };
        let name = name.to_str().context("invalid Windows filename")?;
        let stem = name
            .split('.')
            .next()
            .unwrap()
            .trim_end()
            .to_ascii_uppercase();
        let device = matches!(
            stem.as_str(),
            "AUX" | "PRN" | "NUL" | "CON" | "CONIN$" | "CONOUT$"
        ) || stem
            .strip_prefix("COM")
            .or_else(|| stem.strip_prefix("LPT"))
            .is_some_and(|s| s.chars().count() == 1 && "0123456789¹²³".contains(s));
        ensure!(
            !device && !name.contains(':') && !name.ends_with(['.', ' ']),
            "ambiguous Windows output name: {name}"
        );
    }
    Ok(())
}

pub fn same_name(a: &Path, b: &Path) -> Result<bool> {
    let wide = |p: &Path| {
        p.as_os_str()
            .encode_wide()
            .map(|c| if c == 47 { 92 } else { c })
            .collect::<Vec<u16>>()
    };
    let (a, b) = (wide(a), wide(b));
    // SAFETY: both UTF-16 slices stay alive for the supplied lengths.
    let result = unsafe {
        CompareStringOrdinal(
            a.as_ptr(),
            a.len().try_into()?,
            b.as_ptr(),
            b.len().try_into()?,
            1,
        )
    };
    ok(result)?;
    Ok(result == CSTR_EQUAL)
}

pub(crate) fn rename_exclusive(from: &Path, to: &Path) -> Result<()> {
    let wide = |path: &Path| -> Result<Vec<u16>> {
        let mut units: Vec<_> = path.as_os_str().encode_wide().collect();
        ensure!(!units.contains(&0), "NUL in Windows path");
        units.push(0);
        Ok(units)
    };
    let (from, to) = (wide(from)?, wide(to)?);
    // Zero flags forbid both replacing the destination and copying across volumes.
    // SAFETY: both NUL-terminated UTF-16 paths live through the synchronous call.
    ok(unsafe { MoveFileExW(from.as_ptr(), to.as_ptr(), 0) })?;
    Ok(())
}

// Windows cannot take a byte-range lock on a directory. CREATE_NEW never
// touches an existing file and the kernel removes this marker even on exit.
pub fn lock(dir: &Path) -> io::Result<File> {
    File::options()
        .write(true)
        .create_new(true)
        .share_mode(0)
        .custom_flags(FILE_FLAG_DELETE_ON_CLOSE)
        .open(dir.join(".aseprite-mcp.lock"))
}

fn ok(value: i32) -> io::Result<()> {
    if value == 0 {
        Err(io::Error::last_os_error())
    } else {
        Ok(())
    }
}

fn open(path: &Path, access: u32, flags: u32) -> io::Result<File> {
    File::options()
        .access_mode(access)
        .custom_flags(FILE_FLAG_BACKUP_SEMANTICS | flags)
        .open(path)
}

fn file_id(file: &File) -> Result<Identity> {
    let mut info = FILE_ID_INFO::default();
    // SAFETY: FileIdInfo writes exactly FILE_ID_INFO to our live buffer.
    unsafe {
        ok(GetFileInformationByHandleEx(
            file.as_raw_handle(),
            FileIdInfo,
            (&raw mut info).cast(),
            size_of_val(&info) as u32,
        ))?;
    }
    Ok((
        info.VolumeSerialNumber,
        u128::from_le_bytes(info.FileId.Identifier),
    ))
}

pub fn identity(path: &Path) -> Result<Identity> {
    file_id(&open(path, FILE_READ_ATTRIBUTES, 0)?)
}

pub fn revision(path: &Path) -> Result<Stamp> {
    let file = open(path, FILE_READ_ATTRIBUTES, FILE_FLAG_OPEN_REPARSE_POINT)?;
    let mut info = FILE_BASIC_INFO::default();
    // SAFETY: FileBasicInfo writes a FILE_BASIC_INFO for this same open file.
    unsafe {
        ok(GetFileInformationByHandleEx(
            file.as_raw_handle(),
            FileBasicInfo,
            (&raw mut info).cast(),
            size_of_val(&info) as u32,
        ))?;
    }
    ensure!(
        info.FileAttributes & (FILE_ATTRIBUTE_REPARSE_POINT | FILE_ATTRIBUTE_DIRECTORY) == 0,
        "invalid output file"
    );
    let time = |t: i64| (t / 10_000_000, t % 10_000_000 * 100);
    Ok(Stamp {
        id: file_id(&file)?,
        bytes: file.metadata()?.len(),
        modified: time(info.LastWriteTime),
        changed: time(info.ChangeTime),
    })
}

fn status(code: u32) -> io::Result<()> {
    if code == 0 {
        Ok(())
    } else {
        Err(io::Error::from_raw_os_error(code as i32))
    }
}

struct Allocation(HANDLE);
impl Drop for Allocation {
    fn drop(&mut self) {
        // SAFETY: GetSecurityInfo and SetEntriesInAclW transfer a LocalFree allocation.
        unsafe {
            LocalFree(self.0);
        }
    }
}

fn with_user<T>(use_sid: impl FnOnce(PSID) -> Result<T>) -> Result<T> {
    let mut token = null_mut();
    // SAFETY: a successful open returns one owned token. TOKEN_USER and its SID
    // are stored together in an aligned buffer for the duration of the callback.
    unsafe {
        ok(OpenProcessToken(
            GetCurrentProcess(),
            TOKEN_QUERY,
            &mut token,
        ))
        .context("open process token")?;
        let token = OwnedHandle::from_raw_handle(token);
        let mut data = [0usize; 32];
        let mut len = 0;
        ok(GetTokenInformation(
            token.as_raw_handle(),
            TokenUser,
            data.as_mut_ptr().cast(),
            size_of_val(&data) as u32,
            &mut len,
        ))
        .context("read current user SID")?;
        use_sid((*data.as_ptr().cast::<TOKEN_USER>()).User.Sid)
    }
}

struct Security {
    descriptor: Allocation,
    owner: PSID,
    acl: *mut ACL,
}
fn security(file: &File) -> Result<Security> {
    let (mut descriptor, mut owner, mut acl) = (null_mut(), null_mut(), null_mut());
    // SAFETY: both borrowed pointers live inside the returned descriptor.
    unsafe {
        status(GetSecurityInfo(
            file.as_raw_handle(),
            SE_FILE_OBJECT,
            OWNER_SECURITY_INFORMATION | DACL_SECURITY_INFORMATION,
            &mut owner,
            null_mut(),
            &mut acl,
            null_mut(),
            &mut descriptor,
        ))
        .context("read security descriptor")?;
    }
    let descriptor = Allocation(descriptor);
    ensure!(
        !owner.is_null() && !acl.is_null(),
        "missing file owner or access list"
    );
    Ok(Security {
        descriptor,
        owner,
        acl,
    })
}

// Never substitute the staging folder's possibly broader permissions for
// those of an existing document, including on rollback.
pub fn preserve_acl(source: &Path, outputs: &[&Path]) -> Result<()> {
    let original = security(
        &open(
            source,
            READ_CONTROL | FILE_READ_ATTRIBUTES,
            FILE_FLAG_OPEN_REPARSE_POINT,
        )
        .context("open document for ACL lookup")?,
    )?;
    for path in outputs {
        let file = acl_target(path, WRITE_DAC)?;
        // SAFETY: original owns the ACL throughout the copy.
        unsafe {
            status(SetSecurityInfo(
                file.as_raw_handle(),
                SE_FILE_OBJECT,
                DACL_SECURITY_INFORMATION | PROTECTED_DACL_SECURITY_INFORMATION,
                null_mut(),
                null_mut(),
                original.acl,
                null_mut(),
            ))
            .context("copy document access list")?;
        }
    }
    Ok(())
}

fn acl_target(path: &Path, rights: u32) -> Result<File> {
    // SetSecurityInfo also queries file attributes and the security descriptor
    // while applying inheritance rules to a filesystem object.
    open(
        path,
        rights | READ_CONTROL | FILE_READ_ATTRIBUTES,
        FILE_FLAG_OPEN_REPARSE_POINT,
    )
    .with_context(|| format!("open {} to set permissions", path.display()))
}

// Called only on private staging objects created by this process.
pub fn make_private(path: &Path) -> Result<()> {
    let file = acl_target(path, WRITE_DAC | WRITE_OWNER)?;
    with_user(|user| {
        let entry = EXPLICIT_ACCESS_W {
            grfAccessPermissions: FILE_ALL_ACCESS,
            grfAccessMode: SET_ACCESS,
            grfInheritance: if path.is_dir() {
                OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE
            } else {
                0
            },
            Trustee: TRUSTEE_W {
                TrusteeForm: TRUSTEE_IS_SID,
                TrusteeType: TRUSTEE_IS_USER,
                ptstrName: user.cast(),
                ..Default::default()
            },
        };
        let mut acl = null_mut();
        // SAFETY: the SID and ACL remain allocated until SetSecurityInfo returns.
        unsafe {
            status(SetEntriesInAclW(1, &entry, null_mut(), &mut acl))
                .context("build private access list")?;
            let _guard = Allocation(acl.cast());
            status(SetSecurityInfo(
                file.as_raw_handle(),
                SE_FILE_OBJECT,
                OWNER_SECURITY_INFORMATION
                    | DACL_SECURITY_INFORMATION
                    | PROTECTED_DACL_SECURITY_INFORMATION,
                user,
                null_mut(),
                acl,
                null_mut(),
            ))
            .context("protect private file or directory")?;
        }
        Ok(())
    })
}

pub fn check_directory(path: &Path) -> Result<()> {
    use std::os::windows::fs::MetadataExt;
    let dir = open(
        path,
        READ_CONTROL | FILE_READ_ATTRIBUTES,
        FILE_FLAG_OPEN_REPARSE_POINT,
    )?;
    let meta = dir.metadata()?;
    ensure!(
        meta.is_dir() && meta.file_attributes() & FILE_ATTRIBUTE_REPARSE_POINT == 0,
        "unsafe bridge directory"
    );
    let sd = security(&dir)?;
    // Only accept our own protected, inheritable, single-user ACL. An empty
    // or non-inheritable ACL could leave newly created tickets unprotected.
    with_user(|user| {
        // SAFETY: the OS supplies the descriptor. Inspect the header before
        // treating the ACE as an access-allowed entry with an inline SID.
        unsafe {
            let (mut control, mut revision) = (0, 0);
            ok(GetSecurityDescriptorControl(
                sd.descriptor.0,
                &mut control,
                &mut revision,
            ))?;
            ensure!(
                control & SE_DACL_PROTECTED != 0,
                "bridge permissions must be protected"
            );
            ensure!(
                EqualSid(user, sd.owner) != 0 && (*sd.acl).AceCount == 1,
                "unsafe bridge owner or access list"
            );
            let mut entry = null_mut();
            ok(GetAce(sd.acl, 0, &mut entry))?;
            let header = &*entry.cast::<ACE_HEADER>();
            ensure!(
                u32::from(header.AceType) == ACCESS_ALLOWED_ACE_TYPE
                    && u32::from(header.AceFlags) == OBJECT_INHERIT_ACE | CONTAINER_INHERIT_ACE,
                "unsafe bridge permissions"
            );
            let allowed = &*entry.cast::<ACCESS_ALLOWED_ACE>();
            ensure!(
                EqualSid(user, (&raw const allowed.SidStart).cast_mut().cast()) != 0,
                "unsafe bridge permissions"
            );
        }
        Ok(())
    })
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::writes::Writes;
    use serde_json::json;
    use std::fs;

    #[test]
    fn drive_paths_and_missing_unicode_aliases() -> Result<()> {
        let dir = tempfile::tempdir()?;
        let ordinary = editor_path(&dir.path().canonicalize()?)?;
        assert!(!ordinary.to_str().unwrap().starts_with(r"\\?\"));
        assert_eq!(identity(&ordinary)?, identity(dir.path())?);
        let tabs = json!([{"filename":ordinary.join("Été 像素.png")}]);
        let err = Writes::check_new_outputs(&tabs, &[&ordinary.join("été 像素.PNG")]).unwrap_err();
        assert!(err.to_string().contains("open sprite"));
        for name in [
            "NUL.png",
            "Com1.ase",
            "asset:stream.png",
            "out.png.",
            "out.png ",
        ] {
            assert!(check_path(&ordinary.join(name)).is_err(), "{name}");
        }
        for invalid in [r"C:out.png", r"\\server\share\out.png", r"\\.\NUL"] {
            assert!(check_path(Path::new(invalid)).is_err(), "{invalid}");
        }
        Ok(())
    }

    #[test]
    fn exclusive_lock_never_replaces_an_existing_marker() -> Result<()> {
        let root = tempfile::tempdir()?;
        let path = root.path().join(".aseprite-mcp.lock");
        fs::write(&path, "keep")?;
        assert!(lock(root.path()).is_err());
        assert_eq!(fs::read_to_string(&path)?, "keep");
        fs::remove_file(&path)?;
        let guard = lock(root.path())?;
        assert!(lock(root.path()).is_err());
        drop(guard);
        assert!(!path.try_exists()?);
        Ok(())
    }

    #[test]
    fn bridge_rejects_inherited_acl_and_protects_ticket_directory() -> Result<()> {
        let root = tempfile::tempdir()?;
        make_private(root.path())?;
        check_directory(root.path())?;
        let nested = root.path().join("inherited");
        fs::create_dir(&nested)?;
        assert!(check_directory(&nested).is_err());
        make_private(&nested)?;
        check_directory(&nested)?;
        let file = nested.join("ticket");
        fs::write(&file, "test")?;
        assert!(check_directory(&file).is_err());
        Ok(())
    }

    #[test]
    fn replace_keeps_private_access_and_changes_identity() -> Result<()> {
        let root = tempfile::tempdir()?;
        let path = root.path().join("编辑 file.png");
        fs::write(&path, b"first")?;
        make_private(&path)?;
        let before = revision(&path)?;
        let mut args = json!({"file": path});
        let write = Writes::begin("save_sprite", &mut args, true, false)?;
        let stage = args["_stage"]["file"].as_str().unwrap();
        assert!(!stage.starts_with(r"\\?\"));
        fs::write(stage, b"other")?;
        write.verify("save_sprite", json!({"result":{}}))?;
        assert_ne!(before.id, identity(&path)?);
        assert_eq!(fs::read(&path)?, b"other");
        let sd = security(&File::open(path)?)?;
        // SAFETY: sd retains the descriptor backing its ACL.
        assert_eq!(unsafe { (*sd.acl).AceCount }, 1);
        Ok(())
    }
}
