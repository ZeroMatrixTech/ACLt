// SPDX-License-Identifier: Apache-2.0
// Independent L2 container checks and typed Schema View for objects with a frozen shape.
// Only the declarative type tables are shared with Python. Unfrozen forms fail closed.
use super::*;
use std::sync::OnceLock;

struct Catalog {
    objects: V,
    additional_views: V,
    subject_ids: V,
    profile_v2_import_checks: V,
    profile_bound_roles: V,
    pair_arrays: V,
    types: V,
}

fn rows(value: &V) -> R<&[(V, V)]> {
    if let V::M(rows) = value { Ok(rows) } else { Err("SV-42: declared map".into()) }
}

fn load() -> R<Catalog> {
    let table = parse_json(include_str!("object_types.json"))?;
    let mut types: Vec<(V, V)> = Vec::new();
    let mut sources = Vec::new();
    for text in [
        include_str!("audit_types.json"), include_str!("creation_types.json"),
        include_str!("selection_types.json"), include_str!("method_types.json"),
        include_str!("binding_types.json"), include_str!("runtime_types.json"),
    ] {
        sources.push(parse_json(text)?);
    }
    sources.push(get(&table, "types")?.clone());
    for source in &sources {
        for (name, schema) in rows(source)? {
            need(!types.iter().any(|(known, _)| known == name), "duplicate object type name")?;
            types.push((name.clone(), schema.clone()));
        }
    }
    Ok(Catalog {
        objects: get(&table, "objects")?.clone(),
        additional_views: get(&table, "additional_views")?.clone(),
        subject_ids: get(&table, "subject_ids")?.clone(),
        profile_v2_import_checks: get(&table, "profile_v2_import_checks")?.clone(),
        profile_bound_roles: get(&table, "profile_bound_roles")?.clone(),
        pair_arrays: get(&table, "pair_arrays")?.clone(),
        types: V::M(types),
    })
}

fn catalog() -> R<&'static Catalog> {
    static CATALOG: OnceLock<R<Catalog>> = OnceLock::new();
    CATALOG.get_or_init(load).as_ref().map_err(|error| error.clone())
}

pub(super) fn check_bound_path(path: &str) -> R<()> {
    get(&catalog()?.profile_bound_roles, path).map(|_| ())
}

fn ascending(codes: &[Vec<u8>], message: &str) -> R<()> {
    need(codes.windows(2).all(|pair| pair[0] < pair[1]), message)
}

fn check_pairs(types: &Catalog, owner: &str, field: &str, value: &V) -> R<()> {
    let Ok(names) = get(&types.pair_arrays, &format!("{owner}.{field}")) else { return Ok(()); };
    let mut codes = Vec::new();
    for row in arr(value)? {
        let key = arr(names)?.iter().map(|name| Ok(get(row, txt(name)?)?.clone())).collect::<R<Vec<_>>>()?;
        codes.push(encode(&V::A(key))?);
    }
    ascending(&codes, "SV-42: pair-array order or duplicate")
}

// Type of one declared field, with whether its absence is allowed.
fn field_type<'a>(schema: &'a V, key: &str) -> Option<&'a V> {
    ["fields", "optional"].iter().find_map(|group| get(get(schema, group).ok()?, key).ok())
}

fn is_record(schema: &V) -> bool {
    get(schema, "fields").is_ok()
}

fn scalar(kind: &str) -> &str {
    if kind == "wire-time-range" { "time-range" } else { kind }
}

// This check belongs to Profile v2. Other objects using the same aliases
// retain their own rules, as do the historical method-only carrier experiments.
pub(super) fn is_profile_reference(alias: &str) -> R<bool> {
    let Ok(check) = get(&catalog()?.profile_v2_import_checks, alias) else { return Ok(false); };
    Ok(txt(check)? == "NONEMPTY_BYTES")
}

pub(super) fn profile_import_check(alias: &str, value: &V) -> R<()> {
    if is_profile_reference(alias)? {
        need(!bytes(value)?.is_empty(), &format!("empty Profile v2 import: {alias}"))?;
    }
    Ok(())
}

fn canonical(types: &Catalog, value: &V, schema: &V, owner: &str) -> R<()> {
    if let V::S(name) = schema {
        if let Ok(named) = get(&types.types, name) {
            return canonical(types, value, named, name);
        }
        if name != "native" && name != "external-object" {
            super::project(scalar(name), value, false)?;
        }
        return Ok(());
    }
    if is_record(schema) {
        for (key, item) in rows(value)? {
            // A key outside the declaration is an L1a matter; it has no type here.
            let V::S(key) = key else { continue; };
            if let Some(child) = field_type(schema, key) {
                canonical(types, item, child, "")?;
                check_pairs(types, owner, key, item)?;
            }
        }
        return Ok(());
    }
    if get(schema, "enum").is_ok() || get(schema, "identifier").is_ok() {
        txt(value)?;
        return Ok(());
    }
    if let Ok(alias) = get(schema, "import_") {
        return profile_import_check(txt(alias)?, value);
    }
    let set = get(schema, "set");
    let child = get(schema, "array").or(set.clone())?;
    let mut codes = Vec::new();
    for item in arr(value)? {
        canonical(types, item, child, "")?;
        codes.push(encode(item)?);
    }
    if set.is_ok() { ascending(&codes, "SV-42: set order or duplicate")?; }
    Ok(())
}

pub(super) fn check_profile_containers(profile: &V) -> R<()> {
    if integer(get(profile, "schema_version")?)? != 2 {
        return Ok(());
    }
    canonical(catalog()?, profile, &s("ProfileL2"), "")
}

pub(super) fn verify_profile(profile: &V) -> R<()> {
    super::profile::run("profile-digest", &hex(&encode(profile)?))?;
    check_profile_containers(profile)?;
    super::profile::check_direct_signature(profile)
}

// Inspect the discriminator before walking the map, independent of JSON key order.
// Shared fields follow the original audit declaration. Keep that catalog immutable.
fn profile_schema(base: &V, value: &V, reverse: bool) -> R<V> {
    let method = txt(get(value, "verification_method")?)?;
    let params = super::method_rules::parameter_type(method)?;
    if method == "REEXEC_AUDIT_ONLY" {
        return Ok(base.clone());
    }
    let version = get(value, "schema_version")?;
    let native = super::project("uint", version, reverse)?;
    need(integer(if reverse { &native } else { version })? == 2, "unsupported Schema View version")?;
    let bounded = method == "REEXEC_BOUNDED";
    let mut fields = rows(get(base, "fields")?)?.to_vec();
    for (key, schema) in &mut fields {
        match txt(key)? {
            "verification_method" => *schema = s("text"),
            "method_parameters" => *schema = s(params),
            "failure_mapping" if bounded => *schema = s("BoundedFailureMapping"),
            _ => {}
        }
    }
    fields.push((s("verified_claim_spec"), s("ClaimSpecR8")));
    if bounded {
        fields.push((s("safety_parameters"), s("SafetyR5")));
        fields.push((s("liveness_parameters"), s("LivenessR5")));
    }
    Ok(map(vec![("fields", V::M(fields)), ("optional", get(base, "optional")?.clone())]))
}

fn view(types: &Catalog, value: &V, schema: &V, reverse: bool, owner: &str) -> R<V> {
    if let V::S(name) = schema {
        if name == "template" {
            let result = super::project(name, value, reverse)?;
            super::template(if reverse { &result } else { value })?;
            return Ok(result);
        }
        if name == "Subject" {
            let tag = txt(get(value, "tag")?)?;
            let id_type = get(&types.subject_ids, tag).map_err(|_| "unknown subject tag")?;
            let id = view(types, get(value, "id")?, id_type, reverse, "")?;
            let mut result = vec![("tag", s(tag)), ("id", id)];
            if tag == "OPAQUE_IMPORTED" {
                fields(value, &["tag", "id", "schema_ref"])?;
                let reference = super::project("reference", get(value, "schema_ref")?, reverse)?;
                result.push(("schema_ref", reference));
            } else {
                fields(value, &["tag", "id"])?;
            }
            return Ok(map(result));
        }
        if let Ok(named) = get(&types.types, name) {
            if name == "ReferencesProfile" {
                let result = view(types, value, &profile_schema(named, value, reverse)?, reverse, name)?;
                let profile = if reverse { &result } else { value };
                check_profile_containers(profile)?;
                super::profile::check_direct_signature(profile)?;
                return Ok(result);
            }
            let result = view(types, value, named, reverse, name)?;
            if name == "Event" {
                let tag = super::registration::subject_tag(txt(get(&result, "event_kind")?)?)?;
                need(txt(get(get(&result, "subject_ref")?, "tag")?)? == tag, "SV-120: event kind/subject tag")?;
            }
            return Ok(result);
        }
        return match name.as_str() {
            "native" => Err("wire form not frozen".into()),
            "external-object" => super::project("external", value, reverse),
            other => super::project(scalar(other), value, reverse),
        };
    }
    if is_record(schema) {
        let mut result = Vec::new();
        for (key, item) in rows(value)? {
            let child = field_type(schema, txt(key)?).ok_or("unknown field")?;
            let projected = view(types, item, child, reverse, "")?;
            check_pairs(types, owner, txt(key)?, if reverse { &projected } else { item })?;
            result.push((key.clone(), projected));
        }
        for (key, _) in rows(get(schema, "fields")?)? {
            need(result.iter().any(|(present, _)| present == key), "missing field")?;
        }
        return Ok(V::M(result));
    }
    if let Ok(members) = get(schema, "enum") {
        txt(value)?;
        need(arr(members)?.contains(value), "unknown enum")?;
        return Ok(value.clone());
    }
    if let Ok(kind) = get(schema, "identifier") {
        super::registration::identifier(value, txt(kind)?)?;
        return Ok(value.clone());
    }
    if let Ok(alias) = get(schema, "import_") {
        let kind = if txt(alias)? == "ExternalVersionedObjectRef" { "reference" } else { "bytes" };
        return super::project(kind, value, reverse);
    }
    let set = get(schema, "set");
    let child = get(schema, "array").or(set.clone())?;
    let mut result = Vec::new();
    let mut codes = Vec::new();
    for item in arr(value)? {
        let projected = view(types, item, child, reverse, "")?;
        codes.push(encode(if reverse { &projected } else { item })?);
        result.push(projected);
    }
    if set.is_ok() { ascending(&codes, "set order or duplicate")?; }
    Ok(V::A(result))
}

pub(super) fn run_profile(input: &str) -> R<V> {
    let result = super::profile::run("profile-digest", input)?;
    let profile = decode(&unhex(input)?)?;
    check_profile_containers(&profile)?;
    if get(get(&profile, "method_parameters")?, "predicate_signature").is_ok() {
        super::profile::check_direct_signature(&profile)?;
    }
    Ok(result)
}

pub(super) fn run_object(kind: &str, input: &str, reverse: bool) -> R<V> {
    need(!kind.is_empty(), "missing Schema View type")?;
    let types = catalog()?;
    let schema = get(&types.objects, kind).or_else(|_| get(&types.additional_views, kind)).map_err(|_| "object has no frozen Schema View")?;
    let raw = if reverse {
        encode(&view(types, &parse_json(input)?, schema, true, "")?)?
    } else {
        unhex(input)?
    };
    let value = decode(&raw)?;
    Ok(map(vec![
        ("cbor_hex", s(&hex(&encode(&value)?))),
        ("schema_view", view(types, &value, schema, false, "")?),
        ("sha_consistency_policy", s(SHA_CONSISTENCY_STATUS)),
    ]))
}
