import { useState, useRef, useMemo, useEffect } from "react";
import InfopackHeaderPreview from "../components/InfopackHeaderPreview";
import ClassCodeSource from "../components/ClassCodeSource";
import { fixedClassCode, fixedCurrency, sheetFixedValues, hasSheetFixedValues } from "../utils/sheetClassCode";
import { REVIEW_LABELS, reviewSignature, updateSheetDraft, allSelectedReviewed, selectedConfirmations } from "../utils/selectedSheetReview";
import { useColumnMappings } from "../hooks/useColumnMappings";
import {
  confirmMasterUploadMapping,
  inspectMasterFile,
  prepareMasterUpload,
  skipMasterUploadSheet,
  reparseInfopackHeader,
} from "../services/api";
import { Button, Badge, PageHeader } from "../components/ui";
import {
  ArrowUpTrayIcon,
  ArrowPathIcon,
  CheckCircleIcon,
  ExclamationCircleIcon,
  XMarkIcon,
  MagnifyingGlassIcon,
  ArrowLeftIcon,
  ArrowRightIcon,
  CheckIcon,
  TableCellsIcon,
  DocumentTextIcon,
  InformationCircleIcon,
  CircleStackIcon,
  LockClosedIcon,
  EyeIcon,
  EyeSlashIcon,
} from "@heroicons/react/24/outline";

const MONTHS = [
  { value: "01", label: "01 - Januari",   short: "Jan" },
  { value: "02", label: "02 - Februari",  short: "Feb" },
  { value: "03", label: "03 - Maret",     short: "Mar" },
  { value: "04", label: "04 - April",     short: "Apr" },
  { value: "05", label: "05 - Mei",       short: "Mei" },
  { value: "06", label: "06 - Juni",      short: "Jun" },
  { value: "07", label: "07 - Juli",      short: "Jul" },
  { value: "08", label: "08 - Agustus",   short: "Agt" },
  { value: "09", label: "09 - September", short: "Sep" },
  { value: "10", label: "10 - Oktober",   short: "Okt" },
  { value: "11", label: "11 - November",  short: "Nov" },
  { value: "12", label: "12 - Desember",  short: "Des" },
];

const YEARS = Array.from({ length: 9 }, (_, i) => String(2022 + i));

const WIZARD_STEPS = [
  { id: "UPLOAD",    label: "Upload & Scan File",   subtitle: "Select partner, period & scan headers" },
  { id: "MAPPING",   label: "Scan & Match Columns", subtitle: "Cek kolom Excel terhadap daftar kolom target" },
  { id: "EXECUTING", label: "Process & Save",       subtitle: "Simpan ke database & arsipkan semua kolom" },
];

const UPLOAD_SHEET_STATUS = {
  ready: { label: "Berhasil diproses", tone: "valid" },
  needs_review: { label: "Perlu ditinjau", tone: "warning" },
  skipped: { label: "Tidak dipakai", tone: "neutral" },
  empty: { label: "Kosong", tone: "neutral" },
  error: { label: "Gagal", tone: "danger" },
};

/** Target fields users can map for each dataset type. */
export const TARGET_SEARCH_COLUMNS = [
  {
    dbField: "doc_no",
    label: "Loss Ref",
    required: true,
    sqlType: "VARCHAR(255)",
    description: "Nomor dokumen atau referensi klaim",
    patterns: [/^doc\s*no\.?$/i, /^loss\s*ref(erence)?$/i, /\bclaim\s*(no|number)\b/i],
  },
  {
    dbField: "class_code",
    label: "Class Code",
    required: false,
    sqlType: "VARCHAR(50)",
    description: "Kode kelas bisnis atau COB",
    patterns: [/^class[\s_-]*code$/i, /^classcode$/i, /^cob$/i, /class\s*of\s*business/i],
  },
  {
    dbField: "outstanding",
    label: "Outstanding",
    required: true,
    sqlType: "NUMERIC",
    description: "Nilai cadangan klaim outstanding",
    patterns: [/outstanding/i, /\bnet\s*os\b/i, /\bos\s*amount\b/i],
  },
  {
    dbField: "dol",
    label: "DOL / Date of Loss",
    required: false,
    sqlType: "DATE",
    description: "Tanggal Kejadian Klaim (Date of Loss)",
    patterns: [
      /^dol$/i,
      /^date\s*of\s*loss$/i,
      /^loss\s*date$/i,
      /^tgl\.?\s*dol$/i,
      /^d\.o\.l\.?$/i,
      /^d\s*a\s*t\s*e\s*of\s*loss$/i,
      /trans\s*desc\/dol/i,
      /^dt\s*dol$/i,
      /^tgl_kejadian$/i,
      /^tg_kejadian$/i,
      /^occur$/i,
      /\bdol\b/i,
      /date.*loss|loss.*date/i,
    ],
  },
  {
    dbField: "currency",
    label: "Currency",
    required: false,
    sqlType: "VARCHAR(10)",
    description: "Kode mata uang",
    patterns: [/^currency$/i, /^curr(?:ency)?\s*code$/i],
  },
];

const INFOPACK_TARGET_SEARCH_COLUMNS = [
  {
    dbField: "loss_ref",
    label: "Loss Ref / Claim No",
    required: true,
    sqlType: "TEXT",
    patterns: [
      /(?:loss|claim)\s*(?:ref|reference|no|number|id)/i,
      /document\s*(?:no|number|ref)/i,
      /invoice\s*(?:no|number|ref)/i,
      /\b(?:no|nomor)\s*(?:klaim|dokumen)\b/i,
    ],
  },
  {
    dbField: "class_code",
    label: "Class Code (COB)",
    required: true,
    sqlType: "VARCHAR(50)",
    patterns: [
      /^class[\s_-]*code$/i,
      /^classcode$/i,
      /^cob$/i,
      /class\s*of\s*business/i,
    ],
  },
  {
    dbField: "insured",
    label: "Insured",
    required: false,
    sqlType: "TEXT",
    patterns: [/insured/i, /policyholder/i, /assured/i, /tertanggung/i, /policy\s*name/i],
  },
  {
    dbField: "dol",
    label: "DOL / Date of Loss",
    required: true,
    sqlType: "DATE",
    patterns: [
      /^dol$/i,
      /^date\s*of\s*\/?\s*loss$/i,
      /^loss\s*date$/i,
      /loss.*date|date.*loss/i,
      /\bdol\b/i,
    ],
  },
  {
    dbField: "gross",
    label: "Gross (100% Claim)",
    required: false,
    sqlType: "NUMERIC",
    patterns: [/gross/i, /incurred|bruto/i, /(?:claim|loss)\s*(?:amount|value)/i, /100\s*%\s*(?:claim|loss)/i],
  },
  {
    dbField: "surplus_outstanding",
    label: "Surplus Outstanding",
    required: false,
    sqlType: "NUMERIC",
    patterns: [/sur\s*plus/i],
  },
  {
    dbField: "qs_outstanding",
    label: "QS Outstanding",
    required: false,
    sqlType: "NUMERIC",
    patterns: [/\b(?:qs|qts)\b/i, /quota[\s_-]*share/i],
  },
  {
    dbField: "currency",
    label: "Currency",
    required: false,
    sqlType: "TEXT",
    patterns: [/^currency$/i, /currency\s*code/i, /\bcurr(?:ency)?\b/i],
  },
  {
    dbField: "policy_number",
    label: "Policy Number",
    required: false,
    sqlType: "TEXT",
    patterns: [/policy\s*(?:no|number|#)/i],
  },
  {
    dbField: "policy_comm_date",
    label: "Policy Commencement Date",
    required: false,
    sqlType: "DATE",
    patterns: [
      /policy\s*(?:commencement|comm|inception|start)\s*date/i,
      /\b(?:inception|effective|commencement|cover\s*start)\s*date\b/i,
    ],
  },
  {
    dbField: "policy_expiry_date",
    label: "Policy Expiry Date",
    required: false,
    sqlType: "DATE",
    patterns: [
      /policy\s*(?:expiry|expiration|end)\s*date/i,
      /\b(?:expiry|expiration|cover\s*end)\s*date\b/i,
    ],
  },
];

/** Auto-match Excel headers against the active dataset's target fields. */
function matchExcelColumnsToTargets(excelColumns = [], activeProfile = null, targets = TARGET_SEARCH_COLUMNS) {
  const matchedMap = {}; // { dbField: excelColName }
  const usedCols = new Set();

  targets.forEach((target) => {
    /* 1. Cek dari profil mapping cedant terlebih dahulu (misal profile.dateOfLoss) */
    if (target.dbField === "dol" && activeProfile?.dateOfLoss && activeProfile.dateOfLoss !== "—" && activeProfile.dateOfLoss !== "(Tidak tersedia)") {
      const exactFromProfile = excelColumns.find(
        (c) => c.trim().toLowerCase() === activeProfile.dateOfLoss.trim().toLowerCase()
      );
      if (exactFromProfile) {
        matchedMap[target.dbField] = exactFromProfile;
        usedCols.add(exactFromProfile);
        return;
      }
    }

    /* 2. Cek berdasarkan regex patterns */
    const candidates = excelColumns.filter(
      (column) =>
        !usedCols.has(column) &&
        (target.patterns || []).some((pattern) =>
          pattern.test(String(column).trim())
        )
    );
    if (candidates.length === 1) {
      matchedMap[target.dbField] = candidates[0];
      usedCols.add(candidates[0]);
    }
  });

  return matchedMap;
}

function excelColumnLabel(index) {
  let columnNumber = index + 1;
  let label = "";
  while (columnNumber > 0) {
    const remainder = (columnNumber - 1) % 26;
    label = String.fromCharCode(65 + remainder) + label;
    columnNumber = Math.floor((columnNumber - 1) / 26);
  }
  return label;
}

function keepMappingsPresentInHeaders(mapping, headers, targets = null) {
  const headerLookup = new Map(
    headers.map((header) => [
      String(header).trim().replace(/\s+/g, " ").toLowerCase(),
      header,
    ])
  );
  const allowedFields = targets ? new Set(targets.map((target) => target.dbField)) : null;
  return Object.fromEntries(
    Object.entries(mapping || {}).flatMap(([field, header]) => {
      if (allowedFields && !allowedFields.has(field)) return [];
      if ((field === "class_code" && fixedClassCode(header)) || (field === "currency" && fixedCurrency(header))) return [[field, header]];
      const actualHeader = headerLookup.get(
        String(header || "").trim().replace(/\s+/g, " ").toLowerCase()
      );
      return actualHeader ? [[field, actualHeader]] : [];
    })
  );
}

function normalizeInfopackProfileMapping(mapping) {
  const normalized = { ...(mapping || {}) };
  if (!normalized.loss_ref && normalized.doc_no) {
    normalized.loss_ref = normalized.doc_no;
  }
  if (!normalized.insured && normalized.title) {
    normalized.insured = normalized.title;
  }
  delete normalized.doc_no;
  delete normalized.title;
  return normalized;
}

/** Auto-detect bulan & tahun dari nama file (contoh: "ACA - 08_INDO RE - Os per 31Agt2026...") */
function detectMonthYearFromFilename(filename) {
  const s = String(filename || "").toLowerCase();
  let detectedYear = "";
  const yearMatch = s.match(/\b(202[4-9]|2030)\b/);
  if (yearMatch) detectedYear = yearMatch[1];

  const monthMap = [
    [/jan|januari/, "01"],
    [/feb|februari/, "02"],
    [/mar|maret/, "03"],
    [/apr|april/, "04"],
    [/mei|may/, "05"],
    [/jun|juni/, "06"],
    [/jul|juli/, "07"],
    [/agt|agu|agustus|aug/, "08"],
    [/sep|sept|september/, "09"],
    [/okt|oct|oktober/, "10"],
    [/nov|november/, "11"],
    [/des|dec|desember/, "12"],
  ];
  let detectedMonth = "";
  for (const [regex, mVal] of monthMap) {
    if (regex.test(s)) {
      detectedMonth = mVal;
      break;
    }
  }
  if (!detectedMonth) {
    const numPrefix = s.match(/(?:^|[\s_-])(0[1-9]|1[0-2])(?:_|\s|-)/);
    if (numPrefix) detectedMonth = numPrefix[1];
  }
  return { month: detectedMonth, year: detectedYear };
}

export default function ComparePage({ onNavigate }) {
  const {
    profiles,
    cedants: masterCedants,
    loading: mappingsLoading,
    error: mappingsError,
    dbConnected,
    reload: reloadMappings,
  } = useColumnMappings();

  /* ── Wizard & Form State ── */
  const [currentStep, setCurrentStep] = useState("UPLOAD"); // 'UPLOAD' | 'MAPPING' | 'EXECUTING' | 'SUCCESS'
  const [activeTab, setActiveTab] = useState("os"); // 'os' | 'infopack'
  const [bulan, setBulan] = useState("08");
  const [treatyType, setTreatyType] = useState("");
  const [tahun, setTahun] = useState(String(new Date().getFullYear()));

  /* ── Insurance Company Search & Selection ── */
  const [selectedCedant, setSelectedCedant] = useState(null); // { name, code }
  const [selectedProfileIdx, setSelectedProfileIdx] = useState(0);
  const [cedantQuery, setCedantQuery] = useState("");
  const [cedantDropdownOpen, setCedantDropdownOpen] = useState(false);
  const cedantWrapperRef = useRef(null);

  /* ── File & Inspection State ── */
  const fileInputRef = useRef(null);
  const [file, setFile] = useState(null);
  const [isInspecting, setIsInspecting] = useState(false);
  const [inspectData, setInspectData] = useState(null);
  const [selectedSheet, setSelectedSheet] = useState("");
  const [sheetScope, setSheetScope] = useState("all");
  const [processingSheets, setProcessingSheets] = useState([]);
  const [availableWorkbookSheets, setAvailableWorkbookSheets] = useState([]);
  const inspectRequestRef = useRef(0);
  const [headerRanges, setHeaderRanges] = useState({});
  const [headerPreviewDirty, setHeaderPreviewDirty] = useState(false);
  const [sheetReviews, setSheetReviews] = useState({});
  const [mapping, setMapping] = useState({}); // { dol: "DOL", ... }
  const [filterMode, setFilterMode] = useState("ALL"); // 'ALL' | 'MATCHED' | 'UNMATCHED'
  const [filterText, setFilterText] = useState("");

  /* ── Execution / Upload State ── */
  const [uploadPct, setUploadPct] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [uploadResult, setUploadResult] = useState(null);
  const [preparedUpload, setPreparedUpload] = useState(null);
  const [errorMessage, setErrorMessage] = useState("");

  /* ── Excel Password Modal State (disimpan sementara di memory saja) ── */
  const [excelPassword, setExcelPassword] = useState("");
  const [passwordModal, setPasswordModal] = useState({
    open: false,
    input: "",
    showPassword: false,
    error: "",
    submitting: false,
    pendingAction: null, // 'inspect' | 'prepare'
    pendingFile: null,
    pendingCedant: null,
    skipSelected: false,
  });

  const isInfopack = activeTab === "infopack";
  const selectedReviewMode = sheetScope === "selected";
  const activeReviewMatches = sheetReviews[selectedSheet]?.signature === reviewSignature(mapping, inspectData?.sheet_columns?.[selectedSheet] || [], headerRanges[selectedSheet]);
  const selectionReviewed = allSelectedReviewed(processingSheets, sheetReviews) && activeReviewMatches;
  const tipeData = isInfopack ? "Infopack" : "OS Cedant";
  const targetSearchColumns = isInfopack
    ? inspectData?.target_schema?.length
      ? inspectData.target_schema.map((field) => ({
          ...field,
          patterns:
            INFOPACK_TARGET_SEARCH_COLUMNS.find(
              (target) => target.dbField === field.dbField
            )?.patterns || [],
        }))
      : INFOPACK_TARGET_SEARCH_COLUMNS
    : TARGET_SEARCH_COLUMNS;
  /* ── Unique Insurance Company List ── */
  const allProfilesForTab = useMemo(
    () => profiles.filter((p) => p.tipe_data === (isInfopack ? "Infopack" : "OS Cedant")),
    [profiles, isInfopack]
  );

  const cedantOptions = useMemo(() => {
    const map = new Map();
    masterCedants.forEach((cedant) => {
      const name = String(cedant.cedant_name || cedant.cedant_code || "").trim();
      const code = String(cedant.cedant_code || "").trim();
      if (name && code) {
        map.set(code.toUpperCase(), {
          name,
          code,
          sheets: "All sheets",
          lossRef: "",
          dateOfLoss: "",
        });
      }
    });
    allProfilesForTab.forEach((p) => {
      if (p.cedant) {
        const code = String(p.cedantCode || p.cedant).trim();
        const key = code.toUpperCase();
        map.set(key, {
          ...map.get(key),
          name: p.cedant,
          code,
          sheets: p.sheetMet || "All sheets",
          lossRef: p.lossRef || "",
          dateOfLoss: p.dateOfLoss || "",
        });
      }
    });
    return Array.from(map.values()).sort((a, b) => a.name.localeCompare(b.name, "id"));
  }, [allProfilesForTab, masterCedants]);

  const activeCedantProfiles = useMemo(() => {
    if (!selectedCedant?.name) return [];
    return allProfilesForTab.filter((p) => p.cedant === selectedCedant.name);
  }, [allProfilesForTab, selectedCedant]);

  const currentProfile = activeCedantProfiles[selectedProfileIdx] ?? activeCedantProfiles[0] ?? null;
  const profileMapping = isInfopack
    ? normalizeInfopackProfileMapping(currentProfile?.mapping)
    : currentProfile?.mapping || {};

  const filteredCedants = useMemo(() => {
    if (!cedantQuery.trim()) return cedantOptions;
    const q = cedantQuery.toLowerCase();
    return cedantOptions.filter(
      (c) => c.name.toLowerCase().includes(q) || c.code.toLowerCase().includes(q)
    );
  }, [cedantOptions, cedantQuery]);

  useEffect(() => {
    function handleClickOutside(e) {
      if (cedantWrapperRef.current && !cedantWrapperRef.current.contains(e.target)) {
        setCedantDropdownOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  /* ── Active Sheet Columns & Sample Values ── */
  const scannedColumns = useMemo(() => {
    if (!inspectData || !selectedSheet) return [];
    return inspectData.sheet_columns?.[selectedSheet] || [];
  }, [inspectData, selectedSheet]);

  const sheetSamples = useMemo(() => {
    if (!inspectData || !selectedSheet) return {};
    return inspectData.sheet_samples?.[selectedSheet] || {};
  }, [inspectData, selectedSheet]);

  const sheetRowCount = useMemo(() => {
    if (!inspectData || !selectedSheet) return 0;
    return inspectData.sheet_row_counts?.[selectedSheet] ?? 0;
  }, [inspectData, selectedSheet]);

  useEffect(() => {
    if (!inspectData || inspectData.list_only || !selectedSheet) return;
    setSheetReviews((previous) => updateSheetDraft(previous, selectedSheet, mapping, scannedColumns, headerRanges[selectedSheet]));
  }, [selectedReviewMode, inspectData, selectedSheet, mapping, scannedColumns, headerRanges]);

  /* ── Jalankan Header Scanner (/api/master/inspect) dengan dukungan password opsional ── */
  const runInspectFile = async (rawFile, activeCedantObj, passwordValue = "", options = {}) => {
    const requestId = ++inspectRequestRef.current;
    setIsInspecting(true);
    setErrorMessage("");
    try {
      const fd = new FormData();
      fd.append("file", rawFile);
      fd.append("tipe_data", tipeData);
      {
        const listOnly = options.listOnly ?? sheetScope === "selected";
        if (listOnly) fd.append("list_only", "true");
        if (!listOnly && options.sheets) {
          options.sheets.forEach((name) => fd.append("sheet_names", name));
        }
      }
      if (isInfopack) fd.append("treaty_type", treatyType);
      if (activeCedantObj?.name) fd.append("cedant", activeCedantObj.name);
      if (activeCedantObj?.code) fd.append("cedant_code", activeCedantObj.code);
      if (passwordValue) fd.append("excel_password", passwordValue);

      const res = await inspectMasterFile(fd);
      if (requestId !== inspectRequestRef.current) return false;
      setAvailableWorkbookSheets(res.available_sheets || []);
      setInspectData(res);
      setHeaderRanges({});
      setSheetReviews({});
      setHeaderPreviewDirty(false);
      if (passwordValue) {
        setExcelPassword(passwordValue);
      }
      setPasswordModal((prev) => ({
        ...prev,
        open: false,
        input: "",
        error: "",
        submitting: false,
      }));
      if (res.list_only) {
        setSelectedSheet("");
        setMapping({});
        setPreparedUpload(null);
        return true;
      }

      let resolvedCedant = activeCedantObj;
      if (!resolvedCedant && res.cedant_code) {
        resolvedCedant = {
          name: res.cedant_name || res.cedant_code,
          code: res.cedant_code,
          sheets: "All sheets",
        };
        setSelectedCedant(resolvedCedant);
      }

      const defSheet = res.default_sheet || res.available_sheets?.[0] || "";
      setSelectedSheet(defSheet);

      const cols = res.sheet_columns?.[defSheet] || [];
      const prof = allProfilesForTab.find((p) => p.cedant === resolvedCedant?.name) || null;
      const initialTargetMap = matchExcelColumnsToTargets(
        cols,
        isInfopack ? null : prof,
        targetSearchColumns
      );
      const backendMap = res.auto_mappings?.[defSheet] || {};
      setMapping(keepMappingsPresentInHeaders({
        ...initialTargetMap,
        ...(!isInfopack ? prof?.mapping || {} : {}),
        ...backendMap,
      }, cols, targetSearchColumns));
      setPreparedUpload(null);
      return true;
    } catch (err) {
      if (requestId !== inspectRequestRef.current) return false;
      if (err.code === "EXCEL_PASSWORD_REQUIRED" || err.code === "EXCEL_PASSWORD_INVALID") {
        setPasswordModal({
          open: true,
          input: "",
          showPassword: false,
          error: err.code === "EXCEL_PASSWORD_INVALID" ? err.message : "",
          submitting: false,
          pendingAction: "inspect",
          pendingFile: rawFile,
          pendingCedant: activeCedantObj,
          inspectOptions: options,
          skipSelected: false,
        });
        setInspectData(null);
        return false;
      }
      setErrorMessage(err.message || "Gagal memindai header file Excel. Pastikan backend berjalan di port 8000.");
      setInspectData(null);
      return false;
    } finally {
      if (requestId === inspectRequestRef.current) setIsInspecting(false);
    }
  };

  /* ── Handle File Drop / Select & Run Header Scanner (/api/master/inspect) ── */
  const handleSelectFile = async (rawFile) => {
    if (!rawFile) return;
    const lower = rawFile.name.toLowerCase();
    if (![".xlsx", ".xls", ".xlsm", ".xlsb"].some((ext) => lower.endsWith(ext))) {
      setErrorMessage("Format file tidak didukung. Gunakan file Excel (.xlsx, .xls, .xlsm, atau .xlsb).");
      return;
    }

    setErrorMessage("");
    setFile(rawFile);
    setAvailableWorkbookSheets([]);
    setProcessingSheets([]);
    setInspectData(null);
    setPreparedUpload(null);
    setUploadResult(null);
    setExcelPassword("");

    /* Auto-detect bulan & tahun dari nama file */
    const { month: detM, year: detY } = detectMonthYearFromFilename(rawFile.name);
    if (detM) setBulan(detM);
    if (detY) setTahun(detY);

    /* Auto-detect Insurance Company dari nama file jika belum dipilih */
    let activeCedantObj = selectedCedant;
    if (!activeCedantObj) {
      const upperName = rawFile.name.toUpperCase();
      const filenameTokens = upperName.split(/[^A-Z0-9]+/).filter(Boolean);
      const matchedFromFilename = cedantOptions.find((c) => {
        const cleanName = c.name.replace(/\s*\(.*?\)\s*/g, "").trim().toUpperCase();
        const codeToken = String(c.code || "").toUpperCase().replace(/[^A-Z0-9]/g, "");
        const matchesCode = codeToken.length >= 3 && filenameTokens.includes(codeToken);
        return matchesCode || (cleanName.length >= 3 && upperName.includes(cleanName));
      });
      if (matchedFromFilename) {
        activeCedantObj = matchedFromFilename;
        setSelectedCedant(matchedFromFilename);
        setSelectedProfileIdx(0);
      }
    }

    await runInspectFile(rawFile, activeCedantObj, "");
  };

  const invalidateSheetScan = () => {
    setSheetReviews({});
    inspectRequestRef.current += 1;
    setInspectData(null);
    setPreparedUpload(null);
    setSelectedSheet("");
    setMapping({});
    setUploadResult(null);
    setErrorMessage("");
  };

  const handleSheetScopeChange = (scope) => {
    setSheetScope(scope);
    invalidateSheetScan();
    if (file) runInspectFile(file, selectedCedant, excelPassword, { listOnly: scope === "selected" });
  };

  const handleProcessingSheetToggle = (name, checked) => {
    setProcessingSheets((previous) => availableWorkbookSheets.filter(
      (sheet) => sheet === name ? checked : previous.includes(sheet)
    ));
    invalidateSheetScan();
  };

  const scanSelectedSheets = async () => {
    if (!file || !processingSheets.length) return;
    await runInspectFile(file, selectedCedant, excelPassword, { listOnly: false, sheets: processingSheets });
  };

  /* Saat user mengganti sheet aktif, jalankan pencocokan ulang untuk sheet tersebut */
  const handleSheetChange = (newSheet) => {
    setSelectedSheet(newSheet);
    setHeaderPreviewDirty(false);
    const cols = inspectData?.sheet_columns?.[newSheet] || [];
    const backendMap = inspectData?.auto_mappings?.[newSheet] || {};
    const preparedSheet = preparedUpload?.sheets?.find(
      (sheet) => sheet.sheet_name === newSheet
    );
    const preparedMap = preparedSheet?.suggested_mapping || {};
    const targetMap = matchExcelColumnsToTargets(
      cols,
      isInfopack ? null : currentProfile,
      targetSearchColumns
    );
    setMapping(keepMappingsPresentInHeaders(sheetReviews[newSheet]?.mapping || {
      ...targetMap,
      ...(!isInfopack ? profileMapping : {}),
      ...backendMap,
      ...preparedMap,
    }, cols, targetSearchColumns));
    setErrorMessage(preparedSheet?.error_message || "");
  };

  const handleAutoMatchAgain = () => {
    const cols = inspectData?.sheet_columns?.[selectedSheet] || [];
    const backendMap = inspectData?.auto_mappings?.[selectedSheet] || {};
    const preparedMap = preparedUpload?.sheets?.find(
      (sheet) => sheet.sheet_name === selectedSheet
    )?.suggested_mapping || {};
    const targetMap = matchExcelColumnsToTargets(
      cols,
      isInfopack ? null : currentProfile,
      targetSearchColumns
    );
    setMapping(keepMappingsPresentInHeaders({
      ...targetMap,
      ...(!isInfopack ? profileMapping : {}),
      ...backendMap,
      ...preparedMap,
    }, cols, targetSearchColumns));
  };

  const applyInfopackHeaderBounds = async (first, last, sourceFile, password, dataRanges) => {
    setSubmitting(true);
    try {
    const archived = preparedUpload?.sheets?.find((sheet) => sheet.sheet_name === selectedSheet);
    let headers, samples, suggested, preview, totalRows;
    if (archived?.table_id) {
      const fd = new FormData();
      fd.append("header_start_row", first); fd.append("header_end_row", last);
      dataRanges.forEach(([a,b]) => {fd.append("data_start_rows", a); fd.append("data_end_rows", b);});
      if (sourceFile) fd.append("file", sourceFile);
      if (password) fd.append("excel_password", password);
      const result = await reparseInfopackHeader(archived.table_id, fd);
      headers = result.headers; samples = result.sample_rows?.[0]?.values || {};
      suggested = result.suggested_mapping || {}; preview = result.header_preview;
      totalRows = result.total_rows;
      setPreparedUpload((previous) => ({ ...previous, sheets: previous.sheets.map((sheet) => sheet.table_id === archived.table_id ? {
        ...sheet, headers, suggested_mapping: suggested, total_rows: result.total_rows,
        status: "needs_review", error_message: null,
      } : sheet) }));
    } else {
      const fd = new FormData();
      fd.append("file", file); fd.append("tipe_data", tipeData);
      if (selectedCedant?.code) fd.append("cedant_code", selectedCedant.code);
      if (selectedCedant?.name) fd.append("cedant", selectedCedant.name);
      if (excelPassword) fd.append("excel_password", excelPassword);
      fd.append("sheet_names", selectedSheet); fd.append("header_start_row", first); fd.append("header_end_row", last);
      dataRanges.forEach(([a,b]) => {fd.append("data_start_rows", a); fd.append("data_end_rows", b);});
      const result = await inspectMasterFile(fd);
      headers = result.sheet_columns[selectedSheet]; samples = result.sheet_samples[selectedSheet] || {};
      suggested = result.auto_mappings[selectedSheet] || {}; preview = result.sheet_previews[selectedSheet];
      totalRows = result.sheet_row_counts[selectedSheet];
    }
    setHeaderRanges((previous) => ({ ...previous, [selectedSheet]: { first, last, dataRanges } }));
    setInspectData((previous) => ({ ...previous,
      sheet_columns: { ...previous.sheet_columns, [selectedSheet]: headers },
      sheet_samples: { ...previous.sheet_samples, [selectedSheet]: samples },
      sheet_row_counts: { ...previous.sheet_row_counts, [selectedSheet]: totalRows },
      auto_mappings: { ...previous.auto_mappings, [selectedSheet]: suggested },
      sheet_previews: { ...previous.sheet_previews, [selectedSheet]: preview },
    }));
    setMapping(previous => { const next = keepMappingsPresentInHeaders({ ...matchExcelColumnsToTargets(headers, null, targetSearchColumns), ...suggested }, headers, targetSearchColumns); return {...next,...sheetFixedValues(previous)}; });
    setHeaderPreviewDirty(false);
    return { header_preview: preview };
    } finally { setSubmitting(false); }
  };

  /* Mengubah penugasan kolom Excel ke field target. */
  const handleAssignExcelColumnToTarget = (excelColName, targetDbField) => {
    setMapping((prev) => {
      const next = { ...prev };
      /* Hapus penugasan lama jika kolom Excel ini sebelumnya dipetakan ke target lain */
      targetSearchColumns.forEach((t) => {
        if (t.dbField !== targetDbField && next[t.dbField] === excelColName) {
          delete next[t.dbField];
        }
      });
      if (targetDbField) {
        if (excelColName) {
          next[targetDbField] = excelColName;
        } else {
          delete next[targetDbField];
        }
      }
      return next;
    });
  };

  const matchedTargetCount = targetSearchColumns.filter(
    (target) => Boolean(mapping?.[target.dbField])
  ).length;
  const unmatchedTargetCount = targetSearchColumns.length - matchedTargetCount;
  const missingRequiredTargets = targetSearchColumns.filter(
    (target) => target.required && !mapping?.[target.dbField]
  );
  const missingRequiredCount = missingRequiredTargets.length;

  const decideSelectedSheet = (status) => {
    if (!selectedReviewMode || submitting) return;
    if (status === "confirmed" && (headerPreviewDirty || missingRequiredCount > 0 || scannedColumns.length === 0)) {
      setErrorMessage("Periksa preview header dan petakan field wajib sheet ini sebelum konfirmasi.");
      return;
    }
    setSheetReviews((previous) => ({ ...previous, [selectedSheet]: {
      mapping: { ...mapping }, signature: reviewSignature(mapping, scannedColumns, headerRanges[selectedSheet]), status,
    } }));
    setErrorMessage("");
  };

  /* ── Eksekusi Simpan ke Master Database (Step 2 -> Step 3) ── */
  const executeUpload = async ({ skipSelected = false, passwordOverride = null } = {}) => {
    if (!file) return;
    if (selectedReviewMode && (!selectionReviewed || headerPreviewDirty && sheetReviews[selectedSheet]?.status === "confirmed")) {
      setErrorMessage("Periksa setiap tab dan pilih Konfirmasi, Tinjau nanti, atau Tidak dipakai sebelum memproses.");
      return;
    }
    if (!selectedReviewMode && !skipSelected && (headerPreviewDirty)) {
      setErrorMessage("Periksa dan terapkan batas header terlebih dahulu.");
      return;
    }
    if (sheetScope === "selected" && (!processingSheets.length || !inspectData || inspectData.list_only)) {
      setErrorMessage("Pilih sheet dan jalankan scan terlebih dahulu.");
      return;
    }
    if (isInfopack && !treatyType) {
      setErrorMessage("Pilih tipe INFOPACK: Proportional atau Non-Proportional.");
      return;
    }
    setCurrentStep("EXECUTING");
    setSubmitting(true);
    setUploadPct(0);
    setErrorMessage("");
    const activePassword = passwordOverride !== null ? passwordOverride : excelPassword;

    try {
      let prepared = preparedUpload;
      const preparedSheet = prepared?.sheets?.find(
        (sheet) => sheet.sheet_name === selectedSheet
      );
      if (!preparedSheet) {
        const cedantName = selectedCedant?.name || inspectData?.cedant_name;
        const cedantCode = selectedCedant?.code || inspectData?.cedant_code;
        if (!cedantName && !cedantCode) {
          throw new Error("Cedant belum dipilih atau tidak berhasil dideteksi.");
        }
        const fd = new FormData();
        fd.append("bulan", bulan);
        fd.append("tahun", tahun);
        fd.append("tipe_data", tipeData);
        Object.entries(headerRanges).forEach(([name, bounds]) => {
          fd.append("header_sheet_names", name); fd.append("header_start_rows", bounds.first); fd.append("header_end_rows", bounds.last);
          (bounds.dataRanges || []).forEach(([a,b]) => {fd.append("data_range_sheet_names", name); fd.append("data_start_rows", a); fd.append("data_end_rows", b);});
        });
        if (sheetScope === "selected") {
          processingSheets.forEach((name) => fd.append("sheet_names", name));
        }
      if (isInfopack) fd.append("treaty_type", treatyType);
        if (cedantName) fd.append("cedant", cedantName);
        if (cedantCode) fd.append("cedant_code", cedantCode);
        if (skipSelected) fd.append("skip_sheet_name", selectedSheet);
        if (activePassword) fd.append("excel_password", activePassword);
        fd.append("file", file);
        if (hasSheetFixedValues(mapping) || Object.values(sheetReviews).some(r=>hasSheetFixedValues(r.mapping))) fd.append("defer_confirmation", "true");
        prepared = await prepareMasterUpload(fd, (pct) => setUploadPct(pct));
        setPreparedUpload(prepared);
      }

      const selected = prepared.sheets?.find(
        (item) => item.sheet_name === selectedSheet
      );
      if (!selected) {
        throw new Error("Sheet yang dipilih tidak berhasil disiapkan untuk mapping.");
      }
      setUploadPct(100);
      if (skipSelected && selected.status === "ready") {
        throw new Error("Sheet ini sudah diproses ke Master dan tidak dapat dilewati.");
      }

      let updatedSheets = [...prepared.sheets];
      const results = [];
      const autoErrors = [];

      if (selectedReviewMode) {
        for (const sheet of updatedSheets) {
          if (sheetReviews[sheet.sheet_name]?.status === "skipped" && !["ready", "skipped"].includes(sheet.status)) {
            await skipMasterUploadSheet(sheet.table_id);
            updatedSheets = updatedSheets.map((item) => item.table_id === sheet.table_id ? { ...item, status: "skipped", error_message: null } : item);
          }
        }
      }

      if (skipSelected && selected.status !== "skipped") {
        await skipMasterUploadSheet(selected.table_id);
        updatedSheets = updatedSheets.map((item) =>
          item.table_id === selected.table_id
            ? { ...item, status: "skipped", error_message: null }
            : item
        );
      }

      const eligibleSheets = updatedSheets.filter(
        (item) =>
          !["ready", "skipped", "empty"].includes(item.status) &&
          (item.mapping_complete || hasSheetFixedValues(sheetReviews[item.sheet_name]?.mapping)) &&
          !item.error_message &&
          item.table_id !== selected.table_id
      );
      const sheetsToConfirm = selectedReviewMode ? selectedConfirmations(updatedSheets, sheetReviews) : [...eligibleSheets];
      if (
        !selectedReviewMode && !skipSelected &&
        !["ready", "skipped", "empty"].includes(selected.status) &&
        missingRequiredCount === 0
      ) {
        sheetsToConfirm.push(selected);
      }

      for (const sheet of sheetsToConfirm) {
        const isSelected = sheet.table_id === selected.table_id;
        try {
          const confirmed = await confirmMasterUploadMapping(
            sheet.table_id,
            selectedReviewMode ? sheetReviews[sheet.sheet_name].mapping : isSelected ? mapping : sheetReviews[sheet.sheet_name]?.mapping || sheet.suggested_mapping
          );
          results.push({ ...confirmed, total_rows: sheet.total_rows });
          updatedSheets = updatedSheets.map((item) =>
            item.table_id === sheet.table_id
              ? {
                  ...item,
                  status: "ready",
                  mapping_version: confirmed.mapping_version ?? item.suggested_version,
                  error_message: null,
                  rows_appended: confirmed.rows_appended || 0,
                  rows_updated: confirmed.rows_updated || 0,
                  rows_skipped: confirmed.rows_skipped || 0,
                }
              : item
          );
        } catch (sheetError) {
          updatedSheets = updatedSheets.map((item) =>
            item.table_id === sheet.table_id
              ? { ...item, status: "needs_review", error_message: sheetError.message }
              : item
          );
          if (isSelected && !selectedReviewMode) {
            setPreparedUpload({ ...prepared, sheets: updatedSheets });
            throw sheetError;
          }
          autoErrors.push(`${sheet.sheet_name}: ${sheetError.message}`);
        }
      }

      const pendingSheets = updatedSheets.filter(
        (item) => item.status === "needs_review"
      );
      const skippedSheets = updatedSheets.filter(
        (item) => item.status === "skipped"
      );
      const updatedPrepared = {
        ...prepared,
        status: pendingSheets.length ? "needs_review" : "ready",
        sheets: updatedSheets,
      };
      setPreparedUpload(updatedPrepared);
      if (updatedSheets.some((item) => item.status === "ready")) {
        await reloadMappings();
      }
      const processedSheetCount = updatedSheets.filter(
        (item) => item.status === "ready"
      ).length;
      const messageParts = [
        `${processedSheetCount} sheet berhasil diproses`,
        `${skippedSheets.length} sheet ditandai tidak dipakai`,
      ];
      const rowsAppended = updatedSheets.reduce(
        (sum, item) => sum + (item.rows_appended || 0),
        0
      );
      const rowsUpdated = updatedSheets.reduce(
        (sum, item) => sum + (item.rows_updated || 0),
        0
      );
      const rowsSkipped = updatedSheets.reduce(
        (sum, item) => sum + (item.rows_skipped || 0),
        0
      );
      const replacementResults = results.filter((item) => item.period_replaced);
      if (selected.status === "empty") {
        messageParts.splice(
          0,
          messageParts.length,
          "Sheet berhasil diarsipkan; tidak ada baris data untuk diproses"
        );
      } else {
        messageParts.push(
          `Upload berhasil. ${rowsAppended} baris ditambahkan, ${rowsUpdated} diganti pada periode yang sama, dan ${rowsSkipped} dilewati`
        );
      }
      if (replacementResults.length) {
        const rowsReplaced = replacementResults.reduce(
          (sum, item) => sum + (item.rows_replaced || 0),
          0
        );
        const resultRowsReplaced = replacementResults.reduce(
          (sum, item) => sum + (item.result_rows_replaced || 0),
          0
        );
        const resultRowsAppended = replacementResults.reduce(
          (sum, item) => sum + (item.result_rows_appended || 0),
          0
        );
        messageParts.push(
          `Klaim dengan loss ref dan periode yang sama diganti: ${rowsReplaced} baris Master dan ${resultRowsReplaced} baris hasil lama dihapus; ${rowsAppended} baris Master dan ${resultRowsAppended} baris hasil baru disimpan`
        );
      }
      if (pendingSheets.length) {
        messageParts.push(`${pendingSheets.length} sheet perlu ditinjau`);
      }
      if (autoErrors.length) {
        messageParts.push(`Gagal otomatis: ${autoErrors.join("; ")}`);
      }
      const res = {
        ...updatedPrepared,
        status: updatedPrepared.status,
        batch_status: updatedPrepared.status,
        sheet: selectedSheet,
        total_rows: updatedSheets.reduce(
          (sum, item) => sum + (item.status === "ready" ? item.total_rows || 0 : 0),
          0
        ),
        total_columns: updatedSheets.reduce(
          (sum, item) => sum + (item.headers?.length || 0),
          0
        ),
        total_headers_stored: updatedSheets.reduce(
          (total, item) => total + (item.headers?.length || 0),
          0
        ),
        rows_appended: updatedSheets.reduce((sum, item) => sum + (item.rows_appended || 0), 0),
        rows_updated: updatedSheets.reduce((sum, item) => sum + (item.rows_updated || 0), 0),
        rows_skipped: updatedSheets.reduce((sum, item) => sum + (item.rows_skipped || 0), 0),
        skipped_sheets: skippedSheets,
        pending_sheets: pendingSheets,
        message: `${messageParts.join(". ")}.`,
      };
      setUploadResult(res);
      setCurrentStep("SUCCESS");
    } catch (err) {
      if (err.code === "EXCEL_PASSWORD_REQUIRED" || err.code === "EXCEL_PASSWORD_INVALID") {
        setPasswordModal({
          open: true,
          input: "",
          showPassword: false,
          error: err.code === "EXCEL_PASSWORD_INVALID" ? err.message : "",
          submitting: false,
          pendingAction: "prepare",
          pendingFile: file,
          pendingCedant: selectedCedant,
          skipSelected,
        });
        setCurrentStep("MAPPING");
      } else {
        setErrorMessage(err.message || "Gagal menyimpan data ke Master.");
        setCurrentStep("MAPPING");
      }
    } finally {
      setSubmitting(false);
    }
  };

  const handlePasswordModalSubmit = async (e) => {
    e?.preventDefault();
    const pwd = passwordModal.input.trim();
    if (!pwd) {
      setPasswordModal((prev) => ({
        ...prev,
        error: "Password tidak boleh kosong.",
      }));
      return;
    }
    setPasswordModal((prev) => ({ ...prev, submitting: true, error: "" }));
    if (passwordModal.pendingAction === "inspect") {
      await runInspectFile(passwordModal.pendingFile, passwordModal.pendingCedant, pwd, passwordModal.inspectOptions || {});
    } else if (passwordModal.pendingAction === "prepare") {
      setExcelPassword(pwd);
      setPasswordModal((prev) => ({ ...prev, open: false, submitting: false }));
      await executeUpload({
        skipSelected: passwordModal.skipSelected,
        passwordOverride: pwd,
      });
    }
  };

  const handlePasswordModalClose = () => {
    const wasInspect = passwordModal.pendingAction === "inspect";
    setPasswordModal({
      open: false,
      input: "",
      showPassword: false,
      error: "",
      submitting: false,
      pendingAction: null,
      pendingFile: null,
      pendingCedant: null,
      skipSelected: false,
    });
    if (wasInspect) {
      setFile(null);
      setInspectData(null);
      setExcelPassword("");
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleExecuteSave = () => executeUpload();

  const handleSkipSelectedSheet = () => {
    if (selectedReviewMode) { decideSelectedSheet("skipped"); return; }
    if (!window.confirm(`Tandai sheet "${selectedSheet}" sebagai tidak dipakai?`)) {
      return;
    }
    executeUpload({ skipSelected: true });
  };

  const handleReviewSheet = (sheet) => {
    if (!sheet) return;
    handleSheetChange(sheet.sheet_name);
    setUploadResult(null);
    setCurrentStep("MAPPING");
  };

  const handleResetAll = () => {
    setSheetReviews({});
    setHeaderRanges({});
    setHeaderPreviewDirty(false);
    inspectRequestRef.current += 1;
    setIsInspecting(false);
    setSheetScope("all");
    setProcessingSheets([]);
    setAvailableWorkbookSheets([]);
    setFile(null);
    setInspectData(null);
    setSelectedSheet("");
    setMapping({});
    setUploadResult(null);
    setErrorMessage("");
    setUploadPct(0);
    setCurrentStep("UPLOAD");
    setPreparedUpload(null);
    setExcelPassword("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  };

  const activeStepOrder =
    currentStep === "SUCCESS"
      ? 3
      : WIZARD_STEPS.findIndex((s) => s.id === currentStep);

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 sm:px-6 py-6 space-y-5 font-sans text-[var(--color-ink)] saas-page-enter">
      <PageHeader
        title="Upload Data"
        description="Unggah workbook Excel OS Claim Cedant atau InfoPack (termasuk file ber-password), pindai header, dan simpan ke Master & hasil_rekonsiliasi."
      />

      {/* ── Connected 3-Step Wizard Bar ── */}
      <div className="bg-[var(--color-surface)] border border-[var(--color-line)] rounded-[var(--radius-surface)] px-5 py-3.5 shadow-[var(--shadow-card)] flex flex-wrap items-center justify-between gap-4">
        {WIZARD_STEPS.map((step, idx) => {
          const isCurrent = currentStep === step.id;
          const isCompleted = activeStepOrder > idx;
          return (
            <div key={step.id} className="flex items-center gap-3 flex-1 min-w-[180px]">
              <span
                className={`w-8 h-8 rounded-full flex items-center justify-center font-semibold text-xs shrink-0 transition-all ${
                  isCompleted
                    ? "bg-[var(--color-valid)] text-white"
                    : isCurrent
                      ? "bg-[var(--color-brand)] text-white shadow-sm"
                      : "bg-[var(--color-surface-sunken)] text-[var(--color-ink-muted)] border border-[var(--color-line)]"
                }`}
              >
                {isCompleted ? <CheckIcon className="w-4 h-4 stroke-[2.5]" /> : idx + 1}
              </span>
              <div className="min-w-0">
                <div
                  className={`text-xs font-semibold leading-tight ${
                    isCurrent || isCompleted
                      ? "text-[var(--color-ink)]"
                      : "text-[var(--color-ink-muted)]"
                  }`}
                >
                  {step.label}
                </div>
                <div className="text-[11px] text-[var(--color-ink-muted)] truncate">
                  {step.subtitle}
                </div>
              </div>
              {idx < WIZARD_STEPS.length - 1 && (
                <div
                  className="hidden md:block flex-1 h-px bg-[var(--color-line)] ml-2"
                  aria-hidden="true"
                />
              )}
            </div>
          );
        })}
      </div>

      {/* ── Error Banner ── */}
      {errorMessage && (
        <div
          role="alert"
          className="p-4 bg-[var(--color-danger-soft)] border border-[var(--color-danger)]/25 rounded-[var(--radius-surface)] flex items-center justify-between gap-3 text-[var(--color-danger)] text-[13px]"
        >
          <div className="flex items-center gap-2.5 min-w-0">
            <ExclamationCircleIcon className="w-5 h-5 shrink-0 text-[var(--color-danger)]" />
            <span className="font-medium">{errorMessage}</span>
          </div>
          <button
            type="button"
            onClick={() => setErrorMessage("")}
            className="text-[var(--color-danger)] hover:underline font-semibold text-xs cursor-pointer shrink-0"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════
          STEP 1: UPLOAD & SCAN WORKBOOK HEADERS
      ════════════════════════════════════════════════════════════════════ */}
      {currentStep === "UPLOAD" && (
        <div className="bg-[var(--color-surface)] p-5 sm:p-6 rounded-[var(--radius-surface)] border border-[var(--color-line)] shadow-[var(--shadow-card)] w-full space-y-6 text-sm">
          {/* Header: Title & Dataset Type Toggle */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-4 border-b border-[var(--color-line)] gap-3">
            <div>
              <h2 className="text-xl font-bold text-[var(--color-ink)] tracking-tight">
                Upload OS Claims &amp; InfoPack Files
              </h2>
              <p className="text-xs text-[var(--color-ink-muted)] mt-0.5">
                Pilih Insurance Company, periode cut-off, dan unggah file Excel untuk memindai seluruh header kolom secara otomatis.
              </p>
            </div>

            {/* Dataset Type Switcher */}
            <div className="flex items-center gap-2 self-start sm:self-center">
              <span className="text-[11px] font-bold text-[var(--color-ink-muted)] uppercase tracking-wider">
                Dataset:
              </span>
              <div className="flex bg-[var(--color-surface-sunken)] p-0.5 rounded-[var(--radius-control)] border border-[var(--color-line)]">
                {[
                  { key: "os", label: "OS Claim Cedant" },
                  { key: "infopack", label: "InfoPack" },
                ].map((tab) => (
                  <button
                    key={tab.key}
                    type="button"
                    onClick={() => {
                      setActiveTab(tab.key);
                      setSelectedCedant(null);
                      setSelectedProfileIdx(0);
                      handleResetAll();
                    }}
                    className={`px-3 py-1 text-xs font-bold rounded-[calc(var(--radius-control)-2px)] transition-all cursor-pointer ${
                      activeTab === tab.key
                        ? "bg-[var(--color-surface)] text-[var(--color-brand)] shadow-2xs"
                        : "text-[var(--color-ink-muted)] hover:text-[var(--color-ink)]"
                    }`}
                  >
                    {tab.label}
                  </button>
                ))}
              </div>
            </div>
          </div>

          {/* Database Connection Status Bar (Memuat ke database / Connect status) */}
          <div className="flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 rounded-[var(--radius-control)] bg-[var(--color-surface-sunken)] border border-[var(--color-line)] text-xs">
            <div className="flex items-center gap-2.5 min-w-0">
              <CircleStackIcon className="w-4 h-4 text-[var(--color-brand)] shrink-0" />
              {mappingsLoading ? (
                <span className="text-[var(--color-ink-muted)] font-medium animate-pulse">
                  Memuat mapping database &amp; memeriksa koneksi...
                </span>
              ) : dbConnected ? (
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="w-2 h-2 rounded-full bg-[var(--color-valid)] shrink-0" />
                  <span className="font-semibold text-[var(--color-ink)]">
                    Database Connected
                  </span>
                  <span className="text-[var(--color-ink-muted)]">
                    · {cedantOptions.length} Insurance Company tersedia untuk pencarian
                  </span>
                </div>
              ) : (
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="w-2 h-2 rounded-full bg-amber-500 shrink-0" />
                  <span className="font-semibold text-[var(--color-ink)]">
                    Database Unavailable ({cedantOptions.length} cedant dari database)
                  </span>
                  {mappingsError && (
                    <span className="text-[var(--color-ink-muted)] truncate max-w-md">
                      · Status DB: {mappingsError}
                    </span>
                  )}
                </div>
              )}
            </div>

            <button
              type="button"
              onClick={reloadMappings}
              disabled={mappingsLoading}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-[var(--color-brand)] hover:underline disabled:opacity-50 cursor-pointer shrink-0"
            >
              <ArrowPathIcon className={`w-3.5 h-3.5 ${mappingsLoading ? "animate-spin" : ""}`} />
              <span>Reconnect / Refresh DB</span>
            </button>
          </div>

          {/* Top Configuration: Insurance Company Picker, Period Cut-Off & Status */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start pb-5 border-b border-[var(--color-line)]">
            {/* Insurance Company Selector (tanpa teks dalam kurung cedant) */}
            <div className="lg:col-span-5 relative" ref={cedantWrapperRef}>
              <label className="block font-bold text-[var(--color-ink)] mb-1 text-xs">
                Insurance Company <span className="text-[var(--color-danger)]">*</span>
              </label>
              <div className="relative flex items-center bg-[var(--color-surface-sunken)] border border-[var(--color-line)] rounded-[var(--radius-control)] focus-within:border-[var(--color-brand)] focus-within:bg-[var(--color-surface)] focus-within:ring-2 focus-within:ring-[var(--color-brand)]/15 transition-all">
                <MagnifyingGlassIcon className="w-4 h-4 text-[var(--color-ink-muted)] ml-3 shrink-0" />
                {selectedCedant && (
                  <span className="ml-2 font-mono text-xs uppercase tracking-wider font-semibold text-[var(--color-brand)] bg-[var(--color-brand-soft)] border border-[var(--color-brand-line)] px-2 py-0.5 rounded-[var(--radius-control)] shrink-0">
                    {selectedCedant.code}
                  </span>
                )}
                <input
                  type="text"
                  placeholder={
                    selectedCedant
                      ? selectedCedant.name
                      : "Search company name or code (e.g. ACA, SOMPO, ASKRINDO)..."
                  }
                  value={selectedCedant ? selectedCedant.name : cedantQuery}
                  onChange={(e) => {
                    setCedantQuery(e.target.value);
                    if (selectedCedant) {
                      setSelectedCedant(null);
                      setSelectedProfileIdx(0);
                    }
                    setCedantDropdownOpen(true);
                  }}
                  onFocus={() => setCedantDropdownOpen(true)}
                  className="w-full py-2 px-3 bg-transparent text-xs sm:text-sm font-medium text-[var(--color-ink)] placeholder-[var(--color-ink-muted)] outline-none"
                />
                {(selectedCedant || cedantQuery) && (
                  <button
                    type="button"
                    aria-label="Clear insurance company selection"
                    onClick={() => {
                      setSelectedCedant(null);
                      setSelectedProfileIdx(0);
                      setCedantQuery("");
                    }}
                    className="mr-3 text-[var(--color-ink-muted)] hover:text-[var(--color-danger)] cursor-pointer"
                  >
                    <XMarkIcon className="w-4 h-4" />
                  </button>
                )}
              </div>

              {cedantDropdownOpen && (
                <div className="absolute left-0 right-0 mt-1.5 bg-[var(--color-surface)] border border-[var(--color-line)] rounded-[var(--radius-surface)] shadow-[var(--shadow-overlay)] z-30 max-h-64 overflow-y-auto p-1 scrollbar-none">
                  {filteredCedants.length === 0 ? (
                    <div className="px-3 py-4 text-center text-xs text-[var(--color-ink-muted)] italic">
                      Insurance company tidak ditemukan.
                    </div>
                  ) : (
                    filteredCedants.map((c) => (
                      <button
                        key={c.name}
                        type="button"
                        onClick={() => {
                          setSelectedCedant(c);
                          setSelectedProfileIdx(0);
                          setCedantDropdownOpen(false);
                          setCedantQuery("");
                        }}
                        className={`w-full text-left px-3 py-2 rounded-[var(--radius-control)] text-xs flex items-center justify-between transition-colors cursor-pointer ${
                          selectedCedant?.name === c.name
                            ? "bg-[var(--color-brand-soft)] text-[var(--color-brand)] font-bold"
                            : "hover:bg-[var(--color-surface-sunken)] text-[var(--color-ink-body)]"
                        }`}
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <span className="font-mono text-xs uppercase tracking-wider font-semibold px-2 py-0.5 rounded-[var(--radius-control)] border shrink-0 bg-[var(--color-brand-soft)] text-[var(--color-brand)] border-[var(--color-brand-line)]">
                            {c.code}
                          </span>
                          <span className="truncate font-sans font-medium text-sm text-[var(--color-ink)]">
                            {c.name}
                          </span>
                        </div>
                        <span className="text-[10px] font-mono px-1.5 py-0.5 rounded bg-[var(--color-surface-sunken)] text-[var(--color-ink-muted)] border border-[var(--color-line)] shrink-0 ml-2 max-w-[160px] truncate">
                          {c.sheets}
                        </span>
                      </button>
                    ))
                  )}
                </div>
              )}

              {/* Info profil mapping jika Insurance Company dipilih */}
              {selectedCedant && activeCedantProfiles.length > 1 && (
                <div className="mt-2">
                  <label className="block text-[11px] font-semibold text-[var(--color-ink-muted)] mb-1">
                    Sheet / Variant ({activeCedantProfiles.length} profil tersedia)
                  </label>
                  <select
                    value={selectedProfileIdx}
                    onChange={(e) => setSelectedProfileIdx(Number(e.target.value))}
                    className="w-full py-1.5 px-2.5 bg-[var(--color-surface)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs font-medium text-[var(--color-ink)]"
                  >
                    {activeCedantProfiles.map((p, i) => (
                      <option key={i} value={i}>
                        {p.sheetMet} — DOL: {p.dateOfLoss}
                      </option>
                    ))}
                  </select>
                </div>
              )}

              {(
                <div className="relative mt-2">
                  <div className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--color-brand-line)] flex flex-wrap items-center gap-1.5 text-xs text-[var(--color-brand)]">
                    <InformationCircleIcon className="w-4 h-4 shrink-0" />
                    <label htmlFor="upload-sheet-scope">Sheet:</label>
                    <select id="upload-sheet-scope" value={sheetScope}
                      disabled={submitting || isInspecting || passwordModal.open}
                      onChange={(e) => handleSheetScopeChange(e.target.value)}
                      className="max-w-full bg-[var(--color-surface)] text-[var(--color-brand)] py-1 pr-2 rounded text-xs">
                      <option value="all">All sheets</option>
                      <option value="selected">Pilih sheet tertentu</option>
                    </select>
                    {sheetScope === "selected" && (
                      <details className="relative">
                        <summary className="cursor-pointer px-2 py-1 rounded border border-[var(--color-brand-line)] bg-[var(--color-brand-soft)]">
                          {processingSheets.length} sheet dipilih
                        </summary>
                        <div className="absolute left-0 top-full z-30 mt-1 w-64 max-w-[75vw] p-2 bg-[var(--color-surface)] text-[var(--color-ink)] border border-[var(--color-line)] rounded-[var(--radius-control)] shadow-lg">
                          {!availableWorkbookSheets.length && <p className="p-2 text-[var(--color-ink-muted)]">Unggah file untuk melihat daftar sheet.</p>}
                          <div className="max-h-64 overflow-y-auto">
                            {availableWorkbookSheets.map((name) => (
                              <label key={name} className="flex items-center gap-2 p-2 cursor-pointer hover:bg-[var(--color-surface-sunken)] rounded">
                                <input type="checkbox" checked={processingSheets.includes(name)}
                                  disabled={submitting || isInspecting || passwordModal.open}
                                  onChange={(e) => handleProcessingSheetToggle(name, e.target.checked)} />
                                <span className="break-words min-w-0">{name}</span>
                              </label>
                            ))}
                          </div>
                          <button type="button" disabled={!file || !processingSheets.length || isInspecting || submitting || passwordModal.open}
                            onClick={(e) => { e.currentTarget.closest("details").removeAttribute("open"); scanSelectedSheets(); }}
                            className="w-full mt-2 px-3 py-2 rounded bg-[var(--color-brand)] text-white disabled:opacity-50">
                            Terapkan & scan
                          </button>
                        </div>
                      </details>
                    )}
                    {currentProfile && <span>· Target DOL: <strong className="font-mono">{currentProfile.dateOfLoss}</strong></span>}
                  </div>
                </div>
              )}

            </div>

            {/* Cut-Off Period (Month & Year) */}
            <div className="lg:col-span-4 grid grid-cols-2 gap-2.5">
              <div>
                <label className="block font-bold text-[var(--color-ink)] mb-1 text-xs">
                  Bulan Cut-Off <span className="text-[var(--color-danger)]">*</span>
                </label>
                <select
                  value={bulan}
                  onChange={(e) => { setBulan(e.target.value); setPreparedUpload(null); }}
                  className="w-full h-[38px] px-3 bg-[var(--color-surface-sunken)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs font-semibold text-[var(--color-ink)] focus:outline-none focus:border-[var(--color-brand)] cursor-pointer"
                >
                  {MONTHS.map((m) => (
                    <option key={m.value} value={m.value}>
                      {m.label}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-bold text-[var(--color-ink)] mb-1 text-xs">
                  Tahun <span className="text-[var(--color-danger)]">*</span>
                </label>
                <select
                  value={tahun}
                  onChange={(e) => { setTahun(e.target.value); setPreparedUpload(null); }}
                  className="w-full h-[38px] px-3 bg-[var(--color-surface-sunken)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs font-semibold text-[var(--color-ink)] focus:outline-none focus:border-[var(--color-brand)] cursor-pointer font-mono"
                >
                  {YEARS.map((y) => (
                    <option key={y} value={y}>
                      {y}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            {isInfopack && (
              <div className="lg:col-span-3">
                <label className="block font-bold text-[var(--color-ink)] mb-1 text-xs">
                  Tipe INFOPACK <span className="text-[var(--color-danger)]">*</span>
                </label>
                <select value={treatyType}
                  disabled={submitting || isInspecting}
                  onChange={(e) => { setTreatyType(e.target.value); setPreparedUpload(null); }}
                  className="w-full h-[38px] px-3 bg-[var(--color-surface-sunken)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs font-semibold text-[var(--color-ink)]">
                  <option value="" disabled>Pilih tipe INFOPACK</option>
                  <option value="PROPORTIONAL">Proportional</option>
                  <option value="NON-PROPORTIONAL">Non-Proportional</option>
                </select>
              </div>
            )}

            {/* Pipeline Status Pill */}
            <div className={`${isInfopack ? "lg:col-span-12" : "lg:col-span-3"} flex items-center lg:justify-end lg:mt-5`}>
              {selectedCedant ? (
                <div className="inline-flex items-center gap-2 px-3 py-1.5 h-[38px] rounded-[var(--radius-control)] text-xs bg-[var(--color-surface)] border border-[var(--color-line)] shadow-2xs">
                  <span className="w-2 h-2 rounded-full bg-[var(--color-valid)] shrink-0 animate-pulse" />
                  <span className="font-semibold text-[var(--color-ink)]">Ready for Upload</span>
                </div>
              ) : (
                <div className="inline-flex items-center gap-2 px-3 py-1.5 h-[38px] rounded-[var(--radius-control)] text-xs text-[var(--color-ink-muted)] bg-[var(--color-surface-sunken)]/60 border border-[var(--color-line)]">
                  <span className="w-2 h-2 rounded-full bg-[var(--color-brand)] shrink-0" />
                  <span className="font-medium">Auto-Detect Partner Active</span>
                </div>
              )}
            </div>
          </div>

          {/* Breathable Dropzone */}
          <div
            role="button"
            tabIndex={0}
            aria-label="Upload file Excel klaim"
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              if (e.dataTransfer.files?.[0]) {
                handleSelectFile(e.dataTransfer.files[0]);
              }
            }}
            onClick={() => fileInputRef.current?.click()}
            onKeyDown={(e) => {
              if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                fileInputRef.current?.click();
              }
            }}
            className="border-2 border-dashed rounded-[var(--radius-surface)] p-8 flex flex-col items-center justify-center transition-all border-[var(--color-line-strong)]/60 hover:border-[var(--color-brand)] bg-[var(--color-surface-sunken)]/25 hover:bg-[var(--color-brand-soft)]/15 cursor-pointer group focus:outline-hidden focus:ring-2 focus:ring-[var(--color-brand)]"
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".xlsx,.xls,.xlsm,.xlsb"
              onChange={(e) => {
                if (e.target.files?.[0]) handleSelectFile(e.target.files[0]);
                e.target.value = "";
              }}
              className="hidden"
            />
            <div className="w-11 h-11 rounded-[var(--radius-control)] bg-[var(--color-brand-soft)] text-[var(--color-brand)] flex items-center justify-center mb-2.5 group-hover:scale-105 transition-transform border border-[var(--color-brand-line)]">
              <ArrowUpTrayIcon className="w-5 h-5" />
            </div>
            <p className="font-bold text-xs sm:text-sm text-[var(--color-ink)] text-center">
              Drag &amp; drop file Excel di sini, atau klik untuk memilih file dari komputer
            </p>
            <span className="mt-1 text-[11px] font-mono text-[var(--color-ink-muted)]">
              Format .xlsx, .xls, .xlsm, .xlsb (Maks. 50 MB) · Header kolom akan otomatis di-scan
            </span>
          </div>

          {/* File Queue & Scanned Header Summary */}
          {file && (
            <div className="space-y-4 pt-1">
              <div className="flex flex-wrap items-center justify-between gap-3 pb-3 border-b border-[var(--color-line)]">
                <div className="flex items-center gap-2.5">
                  <h4 className="text-xs font-bold text-[var(--color-ink)] uppercase tracking-wider">
                    File Queue (1)
                  </h4>
                  {isInspecting ? (
                    <Badge tone="brand" dot>
                      Memindai Header Excel...
                    </Badge>
                  ) : inspectData?.list_only ? (
                    <Badge tone="brand" dot>Pilih sheet untuk mulai scan</Badge>
                  ) : inspectData ? (
                    <Badge tone="valid" dot>
                      ✓ {scannedColumns.length} Kolom Header Terdeteksi
                    </Badge>
                  ) : null}
                </div>

                <button
                  type="button"
                  onClick={handleResetAll}
                  className="text-xs text-[var(--color-ink-muted)] hover:text-[var(--color-danger)] font-semibold cursor-pointer"
                >
                  Hapus File
                </button>
              </div>

              <div className="p-4 rounded-[var(--radius-surface)] bg-[var(--color-surface-sunken)]/70 border border-[var(--color-line)] flex flex-col lg:flex-row lg:items-center justify-between gap-4">
                <div className="flex items-start gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-[var(--radius-control)] bg-[var(--color-brand-soft)] text-[var(--color-brand)] border border-[var(--color-brand-line)] flex items-center justify-center shrink-0 mt-0.5">
                    <DocumentTextIcon className="w-5 h-5" />
                  </div>
                  <div className="min-w-0 space-y-1">
                    <div className="flex items-center gap-2 flex-wrap">
                      <span className="font-bold text-sm text-[var(--color-ink)] truncate">
                        {file.name}
                      </span>
                      <span className="text-[11px] font-mono text-[var(--color-ink-muted)] bg-[var(--color-surface)] px-2 py-0.5 rounded border border-[var(--color-line)]">
                        {(file.size / 1024 / 1024).toFixed(2)} MB
                      </span>
                    </div>
                    <div className="flex items-center gap-3 text-xs text-[var(--color-ink-muted)] flex-wrap">
                      <span>
                        Insurance Company:{" "}
                        <strong className="text-[var(--color-ink)]">
                          {selectedCedant?.name || inspectData?.detected_file_tag || "Auto"}
                        </strong>
                      </span>
                      <span>•</span>
                      <span>
                        Baris:{" "}
                        <strong className="font-mono text-[var(--color-ink)]">
                          {sheetRowCount.toLocaleString("id-ID")} rows
                        </strong>
                      </span>
                      <span>•</span>
                      <span>
                        Kolom di Excel:{" "}
                        <strong className="font-mono text-[var(--color-brand)]">
                          {scannedColumns.length} kolom
                        </strong>
                      </span>
                    </div>
                  </div>
                </div>

                {/* Sheet Selector Dropdown */}
                {!inspectData?.list_only && inspectData?.available_sheets?.length > 0 && (
                  <div className="flex items-center gap-2 shrink-0">
                    <label className="text-xs font-semibold text-[var(--color-ink-muted)]">
                      Sheet:
                    </label>
                    <select
                      value={selectedSheet}
                      onChange={(e) => handleSheetChange(e.target.value)}
                      className="px-3 py-1.5 bg-[var(--color-surface)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-xs font-mono font-semibold text-[var(--color-ink)] focus:outline-none focus:border-[var(--color-brand)]"
                    >
                      {(sheetScope === "selected" ? inspectData.scanned_sheets || [] : inspectData.available_sheets).map((sh) => (
                        <option key={sh} value={sh}>
                          {sh} ({inspectData.sheet_columns?.[sh]?.length || 0} cols)
                        </option>
                      ))}
                    </select>
                  </div>
                )}
              </div>

              {/* Action Bar to Proceed to Step 2 */}
              <div className="flex items-center justify-end pt-2">
                <Button
                  variant="primary"
                  icon={ArrowRightIcon}
                  disabled={!file || isInspecting || !inspectData || inspectData.list_only || (selectedReviewMode ? !inspectData.scanned_sheets?.length : scannedColumns.length === 0)}
                  onClick={() => setCurrentStep("MAPPING")}
                >
                  Lanjut ke Tahap 2: Cek Kolom Excel
                </Button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════
          STEP 2: TAMPILAN UI KOLOM-KOLOM DI FILE EXCEL
          - Mencari kolom target (sementara: DOL / Date of Loss -> HIJAU)
          - Sisanya yang tidak ketemu / belum terdaftar di target -> MERAH (dimerahin)
      ════════════════════════════════════════════════════════════════════ */}
      {currentStep === "MAPPING" && inspectData && (
        <div className="space-y-6">
          {selectedReviewMode && <div className="space-y-2">
            <p className="text-xs text-[var(--color-ink-muted)]">Periksa preview dan mapping setiap sheet terpilih. {processingSheets.filter((name) => sheetReviews[name]?.status && sheetReviews[name].status !== "pending").length}/{processingSheets.length} sheet sudah ditentukan.</p>
            <div role="tablist" aria-label="Sheet terpilih untuk ditinjau" className="flex flex-wrap gap-2">
              {processingSheets.map((name, index) => <button key={name} id={`review-sheet-tab-${index}`} role="tab" type="button"
                aria-selected={selectedSheet === name} aria-controls="selected-sheet-review-panel" disabled={submitting}
                onClick={() => handleSheetChange(name)}
                className={`px-3 py-2 rounded-[var(--radius-control)] border text-left text-xs ${selectedSheet === name ? "bg-[var(--color-brand)] text-white border-[var(--color-brand)]" : "bg-[var(--color-surface)] text-[var(--color-ink)] border-[var(--color-line)]"}`}>
                <span className="block font-semibold">{name}</span><span className="block mt-0.5 opacity-80">{REVIEW_LABELS[sheetReviews[name]?.status || "pending"]}</span>
              </button>)}
            </div>
          </div>}
          <div id="selected-sheet-review-panel" role={selectedReviewMode ? "tabpanel" : undefined} aria-labelledby={selectedReviewMode ? `review-sheet-tab-${processingSheets.indexOf(selectedSheet)}` : undefined} className="bg-[var(--color-surface)] rounded-[var(--radius-surface)] border border-[var(--color-line)] p-5 sm:p-6 space-y-6 font-sans shadow-[var(--shadow-card)]">
            {/* Top File & Mapping Status Header */}
            <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-4 pb-5 border-b border-[var(--color-line)]">
              <div className="space-y-2 min-w-0">
                <div className="flex items-center gap-2 flex-wrap">
                  <span className="font-bold text-[11px] uppercase tracking-wider text-[var(--color-brand)] bg-[var(--color-brand-soft)] px-2.5 py-1 rounded-[var(--radius-control)] border border-[var(--color-brand-line)]">
                    {tipeData.toUpperCase()}
                  </span>
                  <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-[var(--radius-control)] bg-[var(--color-surface)] border border-[var(--color-line)]">
                    <span className="font-mono text-xs uppercase tracking-wider font-semibold text-[var(--color-brand)]">
                      {selectedCedant?.code || inspectData.detected_file_tag || "AUTO"}
                    </span>
                    <span className="text-[var(--color-line-strong)]">•</span>
                    <span className="font-sans font-medium text-xs text-[var(--color-ink)]">
                      {selectedCedant?.name || inspectData.cedant_name || "Insurance Company"}
                    </span>
                  </div>
                  <h3
                    className="text-sm sm:text-base font-bold text-[var(--color-ink)] truncate max-w-md"
                    title={file?.name}
                  >
                    {file?.name}
                  </h3>
                </div>

                <div className="flex items-center gap-2 text-xs text-[var(--color-ink-muted)] flex-wrap">
                  <span>
                    Sheet:{" "}
                    <strong className="font-mono text-[var(--color-ink)] font-semibold">
                      {selectedSheet}
                    </strong>
                  </span>
                  <span>•</span>
                  <span>
                    Total Kolom di File Excel:{" "}
                    <strong className="text-[var(--color-ink)] font-semibold">
                      {scannedColumns.length} Kolom
                    </strong>
                  </span>
                  <span>•</span>
                  <span className="text-[var(--color-valid)] font-bold">
                    ✓ Field cocok: {matchedTargetCount}/{targetSearchColumns.length}
                  </span>
                  <span>•</span>
                  <span className="text-rose-600 font-bold">
                    ✕ Belum dipetakan: {unmatchedTargetCount}
                  </span>
                </div>
              </div>

              <div className="flex items-center gap-2 flex-wrap shrink-0">
                <Button
                  variant="secondary"
                  size="sm"
                  icon={ArrowPathIcon}
                  onClick={handleAutoMatchAgain}
                >
                  Scan Ulang Kolom Target
                </Button>
              </div>
            </div>

            {/* Ringkasan konteks dan field inti yang akan dipetakan */}
            <div className="p-4 rounded-[var(--radius-surface)] bg-[var(--color-surface-sunken)] border border-[var(--color-line)] flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="space-y-1">
                <div className="text-xs font-bold uppercase tracking-wider text-[var(--color-ink)]">
                  Konteks Upload
                </div>
                <p className="text-xs text-[var(--color-ink-muted)]">
                  Cedant, bulan, dan tahun diambil dari pilihan upload. Hanya field inti yang perlu dicocokkan; semua kolom Excel tetap diarsipkan.
                </p>
              </div>

              <div className="flex items-center gap-2 flex-wrap shrink-0">
                <span className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)] text-xs font-semibold text-[var(--color-ink)]">
                  Cedant: <strong className="font-mono">{selectedCedant?.code || inspectData.cedant_code || "—"}</strong>
                </span>
                <span className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)] text-xs font-semibold text-[var(--color-ink)]">
                  Bulan: <strong>{bulan || "—"}</strong>
                </span>
                <span className="px-3 py-1.5 rounded-[var(--radius-control)] border border-[var(--color-line)] bg-[var(--color-surface)] text-xs font-semibold text-[var(--color-ink)]">
                  Tahun: <strong>{tahun || "—"}</strong>
                </span>
              </div>
            </div>

            {<InfopackHeaderPreview
              key={selectedSheet}
              sheetName={selectedSheet}
              tableId={preparedUpload?.sheets?.find((sheet) => sheet.sheet_name === selectedSheet)?.table_id}
              preview={preparedUpload ? undefined : inspectData?.sheet_previews?.[selectedSheet]}
              disabled={submitting}
              onDirtyChange={setHeaderPreviewDirty}
              onApply={applyInfopackHeaderBounds}
            />}

            {/* Filter Mode Buttons & Search */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
              <div className="flex items-center gap-1.5 overflow-x-auto scrollbar-none py-0.5">
                {[
                  { id: "ALL", label: `Semua Field (${targetSearchColumns.length})` },
                  { id: "MATCHED", label: `Sudah Dipetakan (${matchedTargetCount})` },
                  { id: "UNMATCHED", label: `Belum Dipetakan (${unmatchedTargetCount})` },
                ].map((mode) => (
                  <button
                    key={mode.id}
                    type="button"
                    onClick={() => setFilterMode(mode.id)}
                    className={`px-3 py-1.5 rounded-lg text-xs font-semibold transition-all cursor-pointer border shrink-0 ${
                      filterMode === mode.id
                        ? "bg-[var(--color-brand)] text-white border-[var(--color-brand)] shadow-2xs"
                        : "bg-[var(--color-surface)] text-[var(--color-ink-muted)] hover:text-[var(--color-ink)] border-[var(--color-line)] hover:bg-[var(--color-surface-sunken)]"
                    }`}
                  >
                    {mode.label}
                  </button>
                ))}
              </div>

              <div className="relative min-w-[220px] max-w-xs">
                <MagnifyingGlassIcon className="w-3.5 h-3.5 absolute left-2.5 top-1/2 -translate-y-1/2 text-[var(--color-ink-muted)]" />
                <input
                  type="text"
                  value={filterText}
                  onChange={(e) => setFilterText(e.target.value)}
                  placeholder="Cari field atau header Excel..."
                  className="w-full pl-8 pr-7 py-1.5 bg-[var(--color-surface)] border border-[var(--color-line)] rounded-lg text-xs font-medium text-[var(--color-ink)] placeholder-[var(--color-ink-muted)] focus:outline-none focus:ring-2 focus:ring-[var(--color-brand)]/20"
                />
                {filterText && (
                  <button
                    type="button"
                    onClick={() => setFilterText("")}
                    className="absolute right-2 top-1/2 -translate-y-1/2 text-[var(--color-ink-muted)] hover:text-[var(--color-ink)] cursor-pointer"
                  >
                    <XMarkIcon className="w-3.5 h-3.5" />
                  </button>
                )}
              </div>
            </div>

            {/* ── TABEL FIELD INTI YANG PERLU DIPETAKAN ── */}
            <div className="border border-[var(--color-line)] rounded-[var(--radius-surface)] overflow-x-auto table-scroll shadow-2xs">
              <table className="w-full text-left border-collapse font-sans text-xs sm:text-[13px]">
                <thead>
                  <tr className="bg-[var(--color-surface-sunken)] border-b border-[var(--color-line)] text-[var(--color-ink-muted)] text-[11px] uppercase font-bold tracking-wider">
                    <th className="py-3 px-3 w-12 text-center border-r border-[var(--color-line)]">No</th>
                    <th className="py-3 px-4 w-3/12 border-r border-[var(--color-line)]">
                      Field yang Dibutuhkan
                    </th>
                    <th className="py-3 px-4 w-4/12 border-r border-[var(--color-line)]">
                      Kolom di File Excel
                    </th>
                    <th className="py-3 px-4 w-3/12 border-r border-[var(--color-line)]">
                      Contoh Nilai
                    </th>
                    <th className="py-3 px-4 w-2/12">Status</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--color-line)] text-[var(--color-ink)]">
                  {targetSearchColumns
                    .filter((target) => {
                      const mappedColumn = mapping?.[target.dbField];
                      if (filterMode === "MATCHED" && !mappedColumn) return false;
                      if (filterMode === "UNMATCHED" && mappedColumn) return false;
                      if (!filterText.trim()) return true;
                      const q = filterText.toLowerCase();
                      const sample = String(sheetSamples[mappedColumn] || "").toLowerCase();
                      return (
                        target.label.toLowerCase().includes(q) ||
                        target.dbField.toLowerCase().includes(q) ||
                        String(mappedColumn || "").toLowerCase().includes(q) ||
                        sample.includes(q)
                      );
                    })
                    .map((target, idx) => {
                      const mappedColumn = mapping?.[target.dbField] || "";
                      const isMatched = Boolean(mappedColumn);
                      const needsMapping = target.required;

                      const rowClass = isMatched
                        ? "bg-[var(--color-valid-soft)]/55 hover:bg-[var(--color-valid-soft)] border-l-4 border-l-[var(--color-valid)]"
                        : needsMapping
                          ? "bg-rose-500/10 hover:bg-rose-500/15 border-l-4 border-l-rose-500"
                          : "bg-[var(--color-surface)] hover:bg-[var(--color-surface-sunken)] border-l-4 border-l-[var(--color-line)]";

                      return (
                        <tr key={target.dbField} className={`transition-colors ${rowClass}`}>
                          <td className="py-3 px-3 text-center font-mono text-xs text-[var(--color-ink-muted)] font-semibold border-r border-[var(--color-line)]">
                            {idx + 1}
                          </td>

                          <td className="py-3 px-4 border-r border-[var(--color-line)]">
                            <span className="font-bold text-xs sm:text-[13px] text-[var(--color-ink)]">
                              {target.label}
                            </span>
                            <span className="block mt-0.5 font-mono text-[10px] text-[var(--color-ink-muted)]">
                              {target.dbField === "doc_no" ? "loss_ref" : target.dbField}
                              {target.required
                                ? " · Wajib"
                                : " · Opsional"}
                            </span>
                          </td>

                          <td className="py-3 px-4 border-r border-[var(--color-line)]">
                            {['class_code','currency'].includes(target.dbField) ? <ClassCodeSource kind={target.dbField==='currency'?'currency':'class'} key={selectedSheet} sheetName={selectedSheet} value={mappedColumn} disabled={submitting} onChange={value=>handleAssignExcelColumnToTarget(value,target.dbField)} options={scannedColumns.map((column,i)=>({value:column,label:`${column} · kolom ${excelColumnLabel(i)}`}))} /> : (
                            <select
                              value={mappedColumn}
                              onChange={(e) =>
                                handleAssignExcelColumnToTarget(e.target.value, target.dbField)
                              }
                              className={`w-full py-1.5 px-2.5 rounded-[var(--radius-control)] text-xs font-semibold border cursor-pointer focus:outline-none ${
                                isMatched
                                  ? "bg-[var(--color-surface)] border-[var(--color-valid)] text-[var(--color-valid)]"
                                  : "bg-[var(--color-surface)] border-rose-300 text-rose-600"
                              }`}
                            >
                              <option value="">— Pilih kolom Excel —</option>
                              {scannedColumns.map((column, columnIndex) => (
                                <option key={column} value={column}>
                                  {column.startsWith("Unnamed:")
                                    ? "NULL"
                                    : column} · kolom {excelColumnLabel(columnIndex)}
                                </option>
                              ))}
                            </select>
                            )}
                          </td>

                          <td className="py-3 px-4 border-r border-[var(--color-line)] font-mono text-xs text-[var(--color-ink-body)]">
                            {(target.dbField === "class_code" ? fixedClassCode(mappedColumn) : target.dbField === "currency" ? fixedCurrency(mappedColumn) : "") ? <span>{fixedClassCode(mappedColumn) || fixedCurrency(mappedColumn)} · semua baris sheet ini</span> : mappedColumn && sheetSamples[mappedColumn] ? (
                              <span
                                className="truncate block max-w-[260px]"
                                title={sheetSamples[mappedColumn]}
                              >
                                {sheetSamples[mappedColumn]}
                              </span>
                            ) : (
                              <span className="text-[var(--color-ink-faint)] italic">
                                {mappedColumn ? "Nilai kosong" : "Pilih kolom untuk melihat contoh"}
                              </span>
                            )}
                          </td>

                          <td className="py-3 px-4">
                            {isMatched ? (
                              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] bg-[var(--color-valid-soft)] text-[var(--color-valid)] font-bold text-[11px] border border-[var(--color-valid)]/30">
                                <CheckCircleIcon className="w-3.5 h-3.5 shrink-0" />
                                <span>TERPETAKAN</span>
                              </span>
                            ) : needsMapping ? (
                              <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-[var(--radius-control)] bg-rose-500/15 text-rose-600 font-bold text-[11px] border border-rose-500/30">
                                <ExclamationCircleIcon className="w-3.5 h-3.5 shrink-0" />
                                <span>WAJIB DIPETAKAN</span>
                              </span>
                            ) : (
                              <span className="inline-flex items-center px-2.5 py-1 rounded-[var(--radius-control)] bg-[var(--color-surface-sunken)] text-[var(--color-ink-muted)] font-bold text-[11px] border border-[var(--color-line)]">
                                OPSIONAL
                              </span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                </tbody>
              </table>
            </div>
          </div>

          {/* Step 2 Footer Actions */}
          <div className="flex flex-wrap items-start justify-between gap-3 pt-1">
            <Button
              variant="secondary"
              icon={ArrowLeftIcon}
              onClick={() => setCurrentStep("UPLOAD")}
            >
              Back to Upload
            </Button>

            <div className="flex flex-col items-end gap-2">
              {missingRequiredCount > 0 && (
                <p className="text-xs font-semibold text-rose-600" role="status">
                  {isInfopack
                    ? "Field Infopack boleh berbeda antar file; petakan field yang tersedia."
                    : "Sheet ini belum lengkap. Sheet lain yang cocok tetap diproses; sheet yang perlu mapping masuk Perlu Ditinjau."}
                </p>
              )}
              <div className="flex flex-wrap items-center justify-end gap-2">
                {selectedReviewMode && <>
                  <Button variant="secondary" disabled={submitting} onClick={() => decideSelectedSheet("deferred")}>Tinjau nanti</Button>
                  <Button variant="secondary" disabled={submitting || headerPreviewDirty || missingRequiredCount > 0 || scannedColumns.length === 0} onClick={() => decideSelectedSheet("confirmed")}>Konfirmasi sheet ini</Button>
                </>}
                <Button
                  variant="secondary"
                  disabled={submitting}
                  onClick={handleSkipSelectedSheet}
                >
                  Tandai Tidak Dipakai
                </Button>
                <Button
                  variant="primary"
                  icon={ArrowRightIcon}
                  disabled={submitting || (selectedReviewMode && (!selectionReviewed || headerPreviewDirty && sheetReviews[selectedSheet]?.status === "confirmed"))}
                  onClick={handleExecuteSave}
                >
                  {selectedReviewMode ? "Proses sheet terpilih" : "Proses Semua Sheet"}
                </Button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════
          STEP 3A: EXECUTING PROGRESS
      ════════════════════════════════════════════════════════════════════ */}
      {currentStep === "EXECUTING" && (
        <div className="bg-[var(--color-surface)] p-6 md:p-8 rounded-[var(--radius-surface)] border border-[var(--color-line)] shadow-[var(--shadow-card)] space-y-6 max-w-2xl mx-auto">
          <div className="text-center space-y-2">
            <div className="w-14 h-14 rounded-[var(--radius-surface)] bg-[var(--color-brand-soft)] text-[var(--color-brand)] flex items-center justify-center mx-auto border border-[var(--color-brand-line)]">
              <ArrowPathIcon className="w-7 h-7 animate-spin" />
            </div>
            <h2 className="text-[var(--text-title)] font-bold text-[var(--color-ink)] tracking-tight">
              Processing &amp; Storing Claims Data
            </h2>
            <p className="text-[var(--text-caption)] text-[var(--color-ink-muted)] max-w-md mx-auto">
              Menyimpan data ke tabel Master dan mengarsipkan seluruh {scannedColumns.length} kolom header beserta baris lengkap...
            </p>
          </div>

          <div className="space-y-2">
            <div className="flex items-center justify-between text-xs font-semibold">
              <span className="text-[var(--color-ink)]">
                {uploadPct < 100
                  ? "Mengunggah workbook..."
                  : "File terkirim; server sedang memproses dan menyimpan..."}
              </span>
              <span className="text-[var(--color-brand)] font-mono">
                {uploadPct < 100 ? `${uploadPct}%` : "Memproses"}
              </span>
            </div>
            <div className="w-full h-2 bg-[var(--color-surface-sunken)] rounded-full overflow-hidden">
              <div
                className={`h-full bg-[var(--color-brand)] rounded-full transition-all duration-300 ${
                  uploadPct >= 100 ? "animate-pulse" : ""
                }`}
                style={{ width: uploadPct < 100 ? `${Math.max(10, uploadPct)}%` : "35%" }}
              />
            </div>
          </div>
        </div>
      )}

      {/* ════════════════════════════════════════════════════════════════════
          STEP 3B: COMPLETED SUMMARY
      ════════════════════════════════════════════════════════════════════ */}
      {currentStep === "SUCCESS" && uploadResult && (
        <div className="bg-[var(--color-surface)] p-6 md:p-8 rounded-[var(--radius-surface)] border border-[var(--color-line)] shadow-[var(--shadow-card)] space-y-6 max-w-3xl mx-auto">
          <div className="flex items-start gap-4 pb-5 border-b border-[var(--color-line)]">
            <div className="w-12 h-12 rounded-full bg-[var(--color-valid-soft)] text-[var(--color-valid)] border border-[var(--color-valid)]/25 flex items-center justify-center shrink-0">
              <CheckCircleIcon className="w-7 h-7" />
            </div>
            <div className="space-y-1">
              <div className="flex items-center gap-2 flex-wrap">
                <h2 className="text-[var(--text-title)] font-bold text-[var(--color-ink)] tracking-tight">
                  Hasil Pemrosesan Upload
                </h2>
                <Badge tone="valid" dot>
                  Job #{uploadResult.job_id}
                </Badge>
                <Badge tone="brand">
                  Batch #{uploadResult.batch_id}
                </Badge>
              </div>
              <p className="text-xs text-[var(--color-ink-muted)]">
                {uploadResult.message}
              </p>
            </div>
          </div>

          {uploadResult.sheets?.length > 0 && (
            <section className="space-y-3" aria-labelledby="upload-sheet-status-title">
              <div>
                <h3
                  id="upload-sheet-status-title"
                  className="text-sm font-bold text-[var(--color-ink)]"
                >
                  Status Sheet ({uploadResult.sheets.length})
                </h3>
                <p className="mt-1 text-xs text-[var(--color-ink-muted)]">
                  Sheet yang perlu ditinjau dapat dipetakan atau ditandai tidak dipakai.
                </p>
              </div>
              <ul className="divide-y divide-[var(--color-line)] rounded-[var(--radius-control)] border border-[var(--color-line)]">
                {uploadResult.sheets.map((sheet) => {
                  const status = UPLOAD_SHEET_STATUS[sheet.status] || {
                    label: sheet.status || "Menunggu",
                    tone: "neutral",
                  };
                  const reviewMessage = sheet.error_message
                    || (sheet.missing_fields?.length
                      ? `Belum dipetakan: ${sheet.missing_fields.join(", ")}`
                      : "Mapping perlu ditinjau.");

                  return (
                    <li
                      key={sheet.table_id ?? sheet.sheet_name}
                      className="flex flex-col gap-3 px-4 py-3 sm:flex-row sm:items-center sm:justify-between"
                    >
                      <div className="min-w-0 space-y-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-sm font-semibold text-[var(--color-ink)]">
                            {sheet.sheet_name || "Sheet"}
                          </span>
                          <Badge tone={status.tone} dot>
                            {status.label}
                          </Badge>
                        </div>
                        {sheet.status === "needs_review" && (
                          <p className="text-xs text-[var(--color-warning)]">
                            {reviewMessage}
                          </p>
                        )}
                      </div>
                      {sheet.status === "needs_review" && (
                        <Button
                          variant="secondary"
                          onClick={() => handleReviewSheet(sheet)}
                          className="shrink-0"
                        >
                          Tinjau / pilih tidak dipakai
                        </Button>
                      )}
                    </li>
                  );
                })}
              </ul>
            </section>
          )}

          {/* Stat Metrics */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3.5">
            <div className="p-4 rounded-[var(--radius-control)] bg-[var(--color-surface-sunken)] border border-[var(--color-line)]">
              <span className="text-[11px] font-semibold text-[var(--color-ink-muted)] block">
                Total Rows Processed
              </span>
              <span className="text-2xl font-bold font-mono text-[var(--color-ink)] mt-1 block">
                {(uploadResult.total_rows ?? 0).toLocaleString("id-ID")}
              </span>
            </div>
            <div className="p-4 rounded-[var(--radius-control)] bg-[var(--color-valid-soft)]/50 border border-[var(--color-valid)]/25">
              <span className="text-[11px] font-semibold text-[var(--color-valid)] block">
                Appended to Master DB
              </span>
              <span className="text-2xl font-bold font-mono text-[var(--color-valid)] mt-1 block">
                {(uploadResult.rows_appended ?? 0).toLocaleString("id-ID")}
              </span>
            </div>
            <div className="p-4 rounded-[var(--radius-control)] bg-[var(--color-surface-sunken)] border border-[var(--color-line)]">
              <span className="text-[11px] font-semibold text-[var(--color-ink-muted)] block">
                Skipped (Duplicate Key)
              </span>
              <span className="text-2xl font-bold font-mono text-[var(--color-ink-body)] mt-1 block">
                {(uploadResult.rows_skipped ?? 0).toLocaleString("id-ID")}
              </span>
            </div>
            <div className="p-4 rounded-[var(--radius-control)] bg-[var(--color-brand-soft)]/50 border border-[var(--color-brand-line)]">
              <span className="text-[11px] font-semibold text-[var(--color-brand)] block">
                Headers Diarsipkan (Semua Sheet)
              </span>
              <span className="text-2xl font-bold font-mono text-[var(--color-brand)] mt-1 block">
                {uploadResult.total_headers_stored ?? uploadResult.total_columns ?? scannedColumns.length} Cols
              </span>
            </div>
          </div>

          <div className="flex items-center justify-between pt-2">
            <Button variant="secondary" onClick={handleResetAll}>
              Upload File Lain
            </Button>
            <div className="flex items-center gap-2.5 flex-wrap justify-end">
              <Button
                variant="secondary"
                onClick={() => onNavigate?.("registry")}
              >
                Buka Activity Log
              </Button>
              <Button
                variant={uploadResult.pending_sheets?.length > 0 ? "secondary" : "primary"}
                icon={TableCellsIcon}
                onClick={() => onNavigate?.("master")}
              >
                Lihat di Master Data (Semua Kolom)
              </Button>
            </div>
          </div>
        </div>
      )}

      {/* ══════════════════════════════════════════════════════════════════
          MODAL: INPUT PASSWORD EXCEL TERPROTEKSI
         ══════════════════════════════════════════════════════════════════ */}
      {passwordModal.open && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/50 backdrop-blur-[2px] p-4"
          role="dialog"
          aria-modal="true"
          aria-labelledby="excel-password-modal-title"
        >
          <div className="w-full max-w-md bg-white rounded-2xl border border-[var(--color-line)] shadow-xl overflow-hidden">
            <div className="flex items-start justify-between gap-3 px-5 py-4 border-b border-[var(--color-line)] bg-[var(--color-surface-sunken)]/50">
              <div className="flex items-center gap-3">
                <div className="h-9 w-9 rounded-xl bg-amber-50 border border-amber-200 flex items-center justify-center shrink-0">
                  <LockClosedIcon className="h-4 w-4 text-amber-600" />
                </div>
                <div>
                  <h3
                    id="excel-password-modal-title"
                    className="text-sm font-bold text-[var(--color-ink)]"
                  >
                    File Excel Dilindungi Password
                  </h3>
                  <p className="text-[11px] text-[var(--color-ink-muted)] mt-0.5 truncate max-w-[260px]">
                    {passwordModal.pendingFile?.name || file?.name || "Workbook terenkripsi"}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={handlePasswordModalClose}
                className="p-1 rounded-lg text-[var(--color-ink-muted)] hover:text-[var(--color-ink)] hover:bg-[var(--color-surface-sunken)] transition-colors"
                aria-label="Tutup modal password"
              >
                <XMarkIcon className="h-4 w-4" />
              </button>
            </div>

            <form onSubmit={handlePasswordModalSubmit} className="p-5 space-y-4">
              <p className="text-xs text-[var(--color-ink-body)] leading-relaxed">
                Masukkan password untuk membuka dan memindai sheet pada file Excel ini.
                Password hanya digunakan sementara saat proses baca dan <strong>tidak disimpan</strong> di server.
              </p>

              <div className="space-y-1.5">
                <label className="text-xs font-semibold text-[var(--color-ink)] block">
                  Password Excel
                </label>
                <div className="relative">
                  <input
                    type={passwordModal.showPassword ? "text" : "password"}
                    value={passwordModal.input}
                    onChange={(e) =>
                      setPasswordModal((prev) => ({
                        ...prev,
                        input: e.target.value,
                        error: "",
                      }))
                    }
                    autoFocus
                    placeholder="Masukkan password file..."
                    className="w-full h-10 pl-3 pr-10 rounded-[var(--radius-control)] border border-[var(--color-line)] bg-white text-sm text-[var(--color-ink)] placeholder:text-[var(--color-ink-muted)] focus:outline-none focus:ring-2 focus:ring-[var(--color-brand)]/25 focus:border-[var(--color-brand)]"
                  />
                  <button
                    type="button"
                    onClick={() =>
                      setPasswordModal((prev) => ({
                        ...prev,
                        showPassword: !prev.showPassword,
                      }))
                    }
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-[var(--color-ink-muted)] hover:text-[var(--color-ink)]"
                    aria-label={passwordModal.showPassword ? "Sembunyikan password" : "Tampilkan password"}
                  >
                    {passwordModal.showPassword ? (
                      <EyeSlashIcon className="h-4 w-4" />
                    ) : (
                      <EyeIcon className="h-4 w-4" />
                    )}
                  </button>
                </div>

                {passwordModal.error && (
                  <div className="flex items-center gap-1.5 text-xs text-[var(--color-danger)] bg-[var(--color-danger-soft)]/70 border border-[var(--color-danger)]/20 rounded-lg px-2.5 py-2 mt-2">
                    <ExclamationCircleIcon className="h-4 w-4 shrink-0" />
                    <span>{passwordModal.error}</span>
                  </div>
                )}
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-[var(--color-line)]">
                <Button
                  type="button"
                  variant="secondary"
                  onClick={handlePasswordModalClose}
                  disabled={passwordModal.submitting}
                >
                  Batal
                </Button>
                <Button
                  type="submit"
                  variant="primary"
                  disabled={passwordModal.submitting || !passwordModal.input.trim()}
                >
                  {passwordModal.submitting ? "Membuka File..." : "Buka File"}
                </Button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
