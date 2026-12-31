use anyhow::{Context, Result, ensure};
use rmcp::{ErrorData, model::*};

const MARKDOWN: &str = "text/markdown";

// Only the reviewed, self-contained documents below are served. A client URI
// is a lookup key and never becomes a filesystem path.
macro_rules! document {
    ($name:literal) => {
        (
            $name,
            include_str!(concat!("../skills/", $name, "/SKILL.md")),
        )
    };
}

const DOCUMENTS: &[(&str, &str)] = &[
    document!("aseprite-animation"),
    document!("aseprite-drawing"),
    document!("aseprite-export"),
    document!("aseprite-inspection"),
    document!("aseprite-palette"),
    document!("aseprite-workspace"),
];

pub struct Skills(Vec<Skill>);

impl Skills {
    pub fn new(hidden: &[String]) -> Result<Self> {
        let mut entries = Vec::with_capacity(DOCUMENTS.len());
        for &(name, text) in DOCUMENTS {
            // Hide a workflow if its instructions or examples reference a missing tool.
            if text
                .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
                .any(|word| hidden.iter().any(|name| name == word))
            {
                continue;
            }
            let (yaml, body) = text
                .strip_prefix("---\n")
                .and_then(|s| s.split_once("\n---\n"))
                .with_context(|| format!("missing frontmatter for {name}"))?;
            let header: SkillFrontmatter = yaml_serde::from_str(yaml).with_context(|| name)?;
            ensure!(
                header.name == name
                    && !header.description.trim().is_empty()
                    && !body.trim().is_empty(),
                "invalid skill {name}"
            );
            let uri = format!("skill://{name}/SKILL.md");
            let file = SkillResource::from_bytes(&uri, text.as_bytes());
            entries.push(Skill::new(uri, header, SkillResources::Files(vec![file])));
        }
        validate_skills(&entries)?;
        Ok(Self(entries))
    }

    pub fn list(&self) -> ListSkillsResult {
        ListSkillsResult::with_all_items(self.0.clone())
    }

    pub fn get(&self, uri: &str) -> Result<GetSkillResult, ErrorData> {
        self.0
            .iter()
            .find(|s| s.uri == uri)
            .cloned()
            .map(GetSkillResult::new)
            .ok_or_else(|| ErrorData::invalid_params("Unknown skill URI", None))
    }

    fn documents(&self) -> impl Iterator<Item = (&Skill, &'static str)> {
        self.0.iter().map(|skill| {
            let text = DOCUMENTS
                .iter()
                .find(|(name, _)| *name == skill.name())
                .expect("known embedded skill")
                .1;
            (skill, text)
        })
    }

    pub fn resources(&self) -> ListResourcesResult {
        ListResourcesResult::with_all_items(
            self.documents()
                .map(|(skill, text)| {
                    Resource::new(&skill.uri, skill.name())
                        .with_description(&skill.frontmatter.description)
                        .with_mime_type(MARKDOWN)
                        .with_size(text.len() as u64)
                })
                .collect(),
        )
    }

    pub fn read(&self, uri: &str) -> Result<ReadResourceResponse, ErrorData> {
        let (_, text) = self
            .documents()
            .find(|(s, _)| s.uri == uri)
            .ok_or_else(|| ErrorData::resource_not_found("Unknown resource URI", None))?;
        let content = ResourceContents::text(text, uri).with_mime_type(MARKDOWN);
        Ok(ReadResourceResult::new(vec![content]).into())
    }
}

// Both lists always fit in a single page, so no cursor can be valid.
pub fn first_page(params: Option<PaginatedRequestParams>) -> Result<(), ErrorData> {
    if params.and_then(|p| p.cursor).is_some() {
        return Err(ErrorData::invalid_params("Unexpected cursor", None));
    }
    Ok(())
}
