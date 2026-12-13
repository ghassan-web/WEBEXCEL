import { useState, useCallback, useEffect, useMemo } from "react";
import {
  UsersIcon,
  ShieldCheckIcon,
  UserPlusIcon,
  ArrowPathIcon,
  ExclamationCircleIcon,
  CheckCircleIcon,
  MagnifyingGlassIcon,
  XMarkIcon,
  PencilSquareIcon,
} from "@heroicons/react/24/outline";
import {
  PageHeader,
  MetricTile,
  Card,
  Button,
  Modal,
  Badge,
  Input,
  Select,
  Table,
  TableHeader,
  TableBody,
  TableRow,
  TableHead,
  TableCell,
  EmptyState,
} from "../components/ui";
import { useAuth } from "../context/AuthContext";
import { listUsers, registerUser, updateUser } from "../services/api";

const INITIAL_CREATE_FORM = {
  username: "",
  email: "",
  full_name: "",
  password: "",
  role: "USER",
};

const INITIAL_EDIT_FORM = {
  id: null,
  username: "",
  full_name: "",
  email: "",
  role: "USER",
  is_active: true,
  password: "",
};

function normalizeRole(role) {
  const r = String(role || "USER").toUpperCase();
  return r === "ADMIN" || r === "ADMINISTRATOR" ? "ADMIN" : "USER";
}

function formatDate(isoStr) {
  if (!isoStr) return { date: "-", time: "" };
  try {
    const d = new Date(isoStr);
    return {
      date: d.toLocaleDateString("id-ID", {
        day: "2-digit",
        month: "short",
        year: "numeric",
      }),
      time: d.toLocaleTimeString("id-ID", {
        hour: "2-digit",
        minute: "2-digit",
        hour12: false,
      }),
    };
  } catch {
    return { date: isoStr, time: "" };
  }
}

export default function UserManagementPage() {
  const { user: currentUser } = useAuth();

  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [pageError, setPageError] = useState("");
  const [busyUserId, setBusyUserId] = useState(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [roleFilter, setRoleFilter] = useState("ALL");

  // Create modal state
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [formData, setFormData] = useState(INITIAL_CREATE_FORM);
  const [formLoading, setFormLoading] = useState(false);
  const [formError, setFormError] = useState("");
  const [formSuccess, setFormSuccess] = useState("");

  // Edit modal state
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [editData, setEditData] = useState(INITIAL_EDIT_FORM);
  const [editLoading, setEditLoading] = useState(false);
  const [editError, setEditError] = useState("");
  const [editSuccess, setEditSuccess] = useState("");

  const fetchUsers = useCallback(async () => {
    setLoading(true);
    setPageError("");
    try {
      const data = await listUsers();
      setUsers(Array.isArray(data) ? data : []);
    } catch (err) {
      setPageError(err.message || "Gagal memuat daftar pengguna dari server.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchUsers();
  }, [fetchUsers]);

  const handleCloseCreateModal = useCallback(() => {
    setCreateModalOpen(false);
    setFormError("");
    setFormSuccess("");
    setFormData(INITIAL_CREATE_FORM);
  }, []);

  const handleOpenCreateModal = useCallback(() => {
    setFormError("");
    setFormSuccess("");
    setFormData(INITIAL_CREATE_FORM);
    setCreateModalOpen(true);
  }, []);

  const handleOpenEditModal = useCallback((targetUser) => {
    setEditError("");
    setEditSuccess("");
    setEditData({
      id: targetUser.id,
      username: targetUser.username || "",
      full_name: targetUser.full_name || targetUser.fullname || "",
      email: targetUser.email || "",
      role: normalizeRole(targetUser.role || targetUser.role_code),
      is_active: Boolean(targetUser.is_active),
      password: "",
    });
    setEditModalOpen(true);
  }, []);

  const handleCloseEditModal = useCallback(() => {
    setEditModalOpen(false);
    setEditError("");
    setEditSuccess("");
    setEditData(INITIAL_EDIT_FORM);
  }, []);

  const handleToggleStatus = useCallback(
    async (targetUser) => {
      if (targetUser.id === currentUser?.id) return;
      setBusyUserId(targetUser.id);
      setPageError("");
      try {
        const nextStatus = !targetUser.is_active;
        await updateUser(targetUser.id, { is_active: nextStatus });
        setUsers((prev) =>
          prev.map((u) =>
            u.id === targetUser.id ? { ...u, is_active: nextStatus } : u
          )
        );
      } catch (err) {
        setPageError(err.message || "Gagal memperbarui status pengguna.");
      } finally {
        setBusyUserId(null);
      }
    },
    [currentUser?.id]
  );

  const handleCreateUser = async (e) => {
    e.preventDefault();
    const trimmedName = formData.full_name.trim();
    const trimmedUser = formData.username.trim();
    const trimmedEmail = formData.email.trim();

    if (!trimmedName || !trimmedUser || !trimmedEmail || !formData.password.trim()) {
      setFormError("Semua field wajib diisi.");
      return;
    }
    if (trimmedUser.length < 3) {
      setFormError("Username minimal 3 karakter.");
      return;
    }
    if (formData.password.length < 6) {
      setFormError("Password awal minimal 6 karakter.");
      return;
    }

    setFormLoading(true);
    setFormError("");
    setFormSuccess("");

    try {
      const res = await registerUser({
        username: trimmedUser,
        email: trimmedEmail,
        full_name: trimmedName,
        password: formData.password,
        role: normalizeRole(formData.role),
      });
      setFormSuccess(
        res?.message || `Akun "@${trimmedUser}" berhasil didaftarkan.`
      );
      await fetchUsers();
      setTimeout(() => {
        handleCloseCreateModal();
      }, 700);
    } catch (err) {
      setFormError(err.message || "Gagal mendaftarkan pengguna baru.");
    } finally {
      setFormLoading(false);
    }
  };

  const handleUpdateUser = async (e) => {
    e.preventDefault();
    if (!editData.id) return;

    const trimmedName = editData.full_name.trim();
    const trimmedEmail = editData.email.trim();
    if (!trimmedName || !trimmedEmail) {
      setEditError("Nama lengkap dan email wajib diisi.");
      return;
    }
    if (editData.password && editData.password.length < 6) {
      setEditError("Password baru minimal 6 karakter.");
      return;
    }

    setEditLoading(true);
    setEditError("");
    setEditSuccess("");

    try {
      const payload = {
        full_name: trimmedName,
        email: trimmedEmail,
        role: normalizeRole(editData.role),
      };
      if (editData.id !== currentUser?.id) {
        payload.is_active = Boolean(editData.is_active);
      }
      if (editData.password) {
        payload.password = editData.password;
      }

      const res = await updateUser(editData.id, payload);
      setEditSuccess(res?.message || "Data pengguna berhasil diperbarui.");
      await fetchUsers();
      setTimeout(() => {
        handleCloseEditModal();
      }, 700);
    } catch (err) {
      setEditError(err.message || "Gagal memperbarui data pengguna.");
    } finally {
      setEditLoading(false);
    }
  };

  const totalUsers = users.length;
  const activeUsers = useMemo(
    () => users.filter((u) => u.is_active).length,
    [users]
  );
  const adminUsers = useMemo(
    () =>
      users.filter((u) => normalizeRole(u.role || u.role_code) === "ADMIN")
        .length,
    [users]
  );
  const standardUsers = useMemo(
    () =>
      users.filter((u) => normalizeRole(u.role || u.role_code) === "USER")
        .length,
    [users]
  );
  const activeRate = totalUsers > 0 ? (activeUsers / totalUsers) * 100 : 100;

  const filteredUsers = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return users.filter((u) => {
      const role = normalizeRole(u.role || u.role_code);
      const matchesRole = roleFilter === "ALL" || role === roleFilter;
      const matchesSearch =
        q === "" ||
        u.full_name?.toLowerCase().includes(q) ||
        u.fullname?.toLowerCase().includes(q) ||
        u.username?.toLowerCase().includes(q) ||
        u.email?.toLowerCase().includes(q);
      return matchesRole && matchesSearch;
    });
  }, [users, roleFilter, searchQuery]);

  return (
    <div className="mx-auto w-full max-w-[1600px] px-4 sm:px-6 py-6 space-y-5 font-sans text-[var(--color-ink)] saas-page-enter">
      {/* Header & Actions */}
      <PageHeader
        title="User Management"
        description="Kelola akun pengguna portal OS Claims, peran otorisasi (RBAC), dan status akses tim."
        actions={
          <div className="flex items-center gap-2.5 shrink-0">
            <Button
              variant="secondary"
              size="sm"
              icon={ArrowPathIcon}
              onClick={fetchUsers}
              loading={loading}
              title="Refresh daftar pengguna"
            >
              Refresh
            </Button>
            <Button
              variant="primary"
              size="sm"
              icon={UserPlusIcon}
              onClick={handleOpenCreateModal}
            >
              Add User
            </Button>
          </div>
        }
      />

      {/* Page Error Alert */}
      {pageError && (
        <div
          role="alert"
          className="bg-[var(--color-danger-soft)] border border-[var(--color-danger)]/30 rounded-[var(--radius-surface)] px-4 py-3 flex items-center justify-between gap-3 text-xs text-[var(--color-danger)]"
        >
          <div className="flex items-center gap-2">
            <ExclamationCircleIcon className="w-4 h-4 shrink-0" />
            <span>{pageError}</span>
          </div>
          <button
            type="button"
            onClick={() => setPageError("")}
            className="hover:opacity-75 cursor-pointer"
            aria-label="Tutup pesan error"
          >
            <XMarkIcon className="w-4 h-4" />
          </button>
        </div>
      )}

      {/* 4 Metric KPI Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <MetricTile
          label="Total Registered Users"
          value={totalUsers.toLocaleString("id-ID")}
          hint="Seluruh akun terdaftar di public.users"
          icon={UsersIcon}
          accent="brand"
          loading={loading}
          type="none"
        />

        <MetricTile
          label="Active Accounts"
          value={activeUsers.toLocaleString("id-ID")}
          hint={`${activeRate.toFixed(0)}% rasio akun aktif`}
          icon={CheckCircleIcon}
          accent="valid"
          loading={loading}
          type="progress"
          progressValue={activeRate}
          progressLabel="Active Ratio"
          progressColor="var(--color-valid)"
        />

        <MetricTile
          label="Administrators"
          value={adminUsers.toLocaleString("id-ID")}
          unit="Admins"
          hint="Akses penuh keamanan & manajemen user"
          icon={ShieldCheckIcon}
          accent="premi"
          loading={loading}
          type="none"
        />

        <MetricTile
          label="Standard Users"
          value={standardUsers.toLocaleString("id-ID")}
          unit="Users"
          hint="Upload Excel, Master Data & OSCLN"
          icon={UsersIcon}
          accent="claim"
          loading={loading}
          type="none"
        />
      </div>

      {/* Main User Directory Card */}
      <Card
        title="User Directory & Access Control"
        description="Daftar anggota tim workspace OS Claims, peran keamanan, dan status aktivasi akun"
        badge={`${filteredUsers.length} Users`}
        padding="none"
      >
        {/* Search & Filter Toolbar */}
        <div className="p-4 border-b border-[var(--color-line)] bg-[var(--color-surface)]">
          <div className="flex flex-col sm:flex-row items-stretch sm:items-center justify-between gap-3">
            {/* Search Input */}
            <div className="relative flex-1 max-w-md">
              <MagnifyingGlassIcon className="w-4 h-4 text-[var(--color-ink-muted)] absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
              <input
                type="text"
                placeholder="Cari nama, username, atau email..."
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                className="w-full pl-9 pr-9 h-9 bg-[var(--color-surface-sunken)] border border-[var(--color-line)] rounded-[var(--radius-control)] text-[13px] text-[var(--color-ink)] placeholder-[var(--color-ink-muted)] focus:outline-none focus:ring-2 focus:ring-[var(--color-brand)]/20 focus:border-[var(--color-brand)] transition-all font-medium"
              />
              {searchQuery && (
                <button
                  type="button"
                  aria-label="Hapus pencarian pengguna"
                  onClick={() => setSearchQuery("")}
                  className="absolute right-3 top-1/2 -translate-y-1/2 text-[var(--color-ink-muted)] hover:text-[var(--color-ink)] cursor-pointer"
                >
                  <XMarkIcon className="w-3.5 h-3.5" />
                </button>
              )}
            </div>

            {/* Role Filter & Reset */}
            <div className="flex items-center gap-2">
              <div className="w-44">
                <Select
                  id="filter_role"
                  aria-label="Filter berdasarkan peran"
                  value={roleFilter}
                  onChange={(e) => setRoleFilter(e.target.value)}
                  options={[
                    { value: "ALL", label: "All Roles" },
                    { value: "ADMIN", label: "Administrator" },
                    { value: "USER", label: "Standard User" },
                  ]}
                  className="h-9 py-1.5 text-[13px] bg-[var(--color-surface-sunken)]"
                />
              </div>

              {(searchQuery || roleFilter !== "ALL") && (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setSearchQuery("");
                    setRoleFilter("ALL");
                  }}
                  icon={XMarkIcon}
                  title="Reset filter"
                >
                  Reset
                </Button>
              )}
            </div>
          </div>
        </div>

        {/* Users Table */}
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>User Account</TableHead>
              <TableHead>Username</TableHead>
              <TableHead>Email Address</TableHead>
              <TableHead align="center">Role</TableHead>
              <TableHead align="center">Status</TableHead>
              <TableHead>Registered At</TableHead>
              <TableHead>Last Activity</TableHead>
              <TableHead align="right">Actions</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {loading && users.length === 0 ? (
              <TableRow>
                <TableCell colSpan={8} className="py-12 text-center text-xs text-[var(--color-ink-muted)]">
                  Memuat daftar pengguna...
                </TableCell>
              </TableRow>
            ) : filteredUsers.length === 0 ? (
              <TableRow>
                <TableCell colSpan={8} className="py-10">
                  <EmptyState
                    title="Tidak ada pengguna ditemukan"
                    description={
                      searchQuery
                        ? `Tidak ada akun yang cocok dengan pencarian "${searchQuery}".`
                        : "Belum ada akun pengguna terdaftar."
                    }
                    action={
                      <Button
                        variant="primary"
                        size="sm"
                        icon={UserPlusIcon}
                        onClick={handleOpenCreateModal}
                      >
                        Add New User
                      </Button>
                    }
                  />
                </TableCell>
              </TableRow>
            ) : (
              filteredUsers.map((u) => {
                const role = normalizeRole(u.role || u.role_code);
                const isAdmin = role === "ADMIN";
                const isCurrent = u.id === currentUser?.id;
                const displayName = u.full_name || u.fullname || u.username;
                const createdTime = formatDate(u.created_at);
                const lastLoginTime = formatDate(u.last_login_at);
                const isBusy = busyUserId === u.id;

                return (
                  <TableRow key={u.id}>
                    {/* User Account */}
                    <TableCell className="whitespace-nowrap">
                      <div className="flex items-center gap-3">
                        <div
                          className={`w-8 h-8 rounded-[var(--radius-control)] flex items-center justify-center font-bold text-xs shrink-0 ${
                            isAdmin
                              ? "bg-[var(--color-brand)] text-white shadow-sm"
                              : "bg-[var(--color-brand-soft)] text-[var(--color-brand)] border border-[var(--color-brand-line)]"
                          }`}
                        >
                          {displayName.charAt(0).toUpperCase()}
                        </div>
                        <div>
                          <div className="flex items-center gap-2">
                            <span className="font-semibold text-[var(--color-ink)] text-[13px]">
                              {displayName}
                            </span>
                            {isCurrent && (
                              <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-[var(--color-valid-soft)] text-[var(--color-valid)] border border-[var(--color-valid)]/30">
                                You
                              </span>
                            )}
                          </div>
                          <span className="text-xs text-[var(--color-ink-muted)] block">
                            ID: #{u.id}
                          </span>
                        </div>
                      </div>
                    </TableCell>

                    {/* Username */}
                    <TableCell className="font-mono text-[13px] text-[var(--color-ink)] font-medium whitespace-nowrap">
                      @{u.username}
                    </TableCell>

                    {/* Email */}
                    <TableCell className="text-[var(--color-ink)] whitespace-nowrap">
                      {u.email}
                    </TableCell>

                    {/* Role */}
                    <TableCell align="center">
                      <Badge tone={isAdmin ? "brand" : "premi"}>{role}</Badge>
                    </TableCell>

                    {/* Interactive Status Pill */}
                    <TableCell align="center">
                      <button
                        type="button"
                        disabled={isCurrent || isBusy}
                        onClick={() => handleToggleStatus(u)}
                        title={
                          isCurrent
                            ? "Akun sesi aktif saat ini tidak dapat dinonaktifkan"
                            : `Klik untuk mengubah status menjadi ${
                                u.is_active ? "Inactive" : "Active"
                              }`
                        }
                        className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[11px] font-semibold transition-opacity ${
                          isCurrent || isBusy
                            ? "cursor-default opacity-75"
                            : "cursor-pointer hover:opacity-80"
                        } ${
                          u.is_active
                            ? "bg-[var(--color-valid-soft)] text-[var(--color-valid)] border border-[var(--color-valid)]/30"
                            : "bg-[var(--color-surface-sunken)] text-[var(--color-ink-muted)] border border-[var(--color-line)]"
                        }`}
                      >
                        <span
                          className={`w-1.5 h-1.5 rounded-full ${
                            u.is_active
                              ? "bg-[var(--color-valid)]"
                              : "bg-[var(--color-ink-muted)]"
                          }`}
                        />
                        {isBusy ? "Updating..." : u.is_active ? "Active" : "Inactive"}
                      </button>
                    </TableCell>

                    {/* Registered At */}
                    <TableCell className="whitespace-nowrap">
                      <span className="text-xs font-medium text-[var(--color-ink)] block">
                        {createdTime.date}
                      </span>
                      <span className="text-xs font-mono text-[var(--color-ink-muted)]">
                        {createdTime.time}
                      </span>
                    </TableCell>

                    {/* Last Login */}
                    <TableCell className="whitespace-nowrap">
                      {u.last_login_at ? (
                        <>
                          <span className="text-xs font-medium text-[var(--color-ink)] block">
                            {lastLoginTime.date}
                          </span>
                          <span className="text-xs font-mono text-[var(--color-ink-muted)]">
                            {lastLoginTime.time}
                          </span>
                        </>
                      ) : (
                        <span className="text-xs text-[var(--color-ink-muted)] italic">
                          Never
                        </span>
                      )}
                    </TableCell>

                    {/* Actions */}
                    <TableCell align="right" className="whitespace-nowrap">
                      <Button
                        variant="secondary"
                        size="sm"
                        icon={PencilSquareIcon}
                        onClick={() => handleOpenEditModal(u)}
                        title={`Edit akun ${u.username}`}
                      >
                        Edit
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })
            )}
          </TableBody>
        </Table>
      </Card>

      {/* Add User Modal */}
      <Modal
        open={createModalOpen}
        onClose={handleCloseCreateModal}
        title="Add New User Account"
        description="Daftarkan anggota tim baru dengan hak akses berbasis peran (RBAC) ke workspace."
        size="md"
        actions={
          <div className="flex items-center justify-end gap-2.5 w-full">
            <Button
              variant="secondary"
              onClick={handleCloseCreateModal}
              disabled={formLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleCreateUser}
              loading={formLoading}
              icon={UserPlusIcon}
            >
              Register User
            </Button>
          </div>
        }
      >
        <form onSubmit={handleCreateUser} className="space-y-4 text-[13px]">
          {formError && (
            <div
              role="alert"
              className="p-3 bg-[var(--color-danger-soft)] border border-[var(--color-danger)]/30 rounded-[var(--radius-control)] text-[var(--color-danger)] flex items-center gap-2 text-xs"
            >
              <ExclamationCircleIcon className="w-4 h-4 shrink-0" />
              <span>{formError}</span>
            </div>
          )}

          {formSuccess && (
            <div className="p-3 bg-[var(--color-valid-soft)] border border-[var(--color-valid)]/30 rounded-[var(--radius-control)] text-[var(--color-valid)] flex items-center gap-2 text-xs">
              <CheckCircleIcon className="w-4 h-4 shrink-0" />
              <span>{formSuccess}</span>
            </div>
          )}

          <Input
            id="field_full_name"
            label="Full Name"
            placeholder="Masukkan nama lengkap"
            value={formData.full_name}
            onChange={(e) =>
              setFormData((prev) => ({ ...prev, full_name: e.target.value }))
            }
            required
            autoComplete="name"
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Input
              id="field_username"
              label="Username"
              placeholder="Contoh: operator.os3"
              value={formData.username}
              onChange={(e) =>
                setFormData((prev) => ({ ...prev, username: e.target.value }))
              }
              required
              autoComplete="username"
            />

            <Select
              id="field_role"
              label="Authorization Role"
              value={formData.role}
              onChange={(e) =>
                setFormData((prev) => ({ ...prev, role: e.target.value }))
              }
              options={[
                { value: "USER", label: "User (Upload & Reconcile)" },
                { value: "ADMIN", label: "Administrator (Full Access)" },
              ]}
            />
          </div>

          <Input
            id="field_email"
            type="email"
            label="Corporate Email Address"
            placeholder="nama@indonesiare.co.id"
            value={formData.email}
            onChange={(e) =>
              setFormData((prev) => ({ ...prev, email: e.target.value }))
            }
            required
            autoComplete="email"
          />

          <Input
            id="field_password"
            type="password"
            label="Initial Account Password"
            placeholder="Minimal 6 karakter"
            value={formData.password}
            onChange={(e) =>
              setFormData((prev) => ({ ...prev, password: e.target.value }))
            }
            required
            autoComplete="new-password"
          />
        </form>
      </Modal>

      {/* Edit User Modal */}
      <Modal
        open={editModalOpen}
        onClose={handleCloseEditModal}
        title={`Edit User — @${editData.username}`}
        description="Perbarui profil, peran RBAC, status aktif, atau reset password pengguna."
        size="md"
        actions={
          <div className="flex items-center justify-end gap-2.5 w-full">
            <Button
              variant="secondary"
              onClick={handleCloseEditModal}
              disabled={editLoading}
            >
              Cancel
            </Button>
            <Button
              variant="primary"
              onClick={handleUpdateUser}
              loading={editLoading}
              icon={PencilSquareIcon}
            >
              Save Changes
            </Button>
          </div>
        }
      >
        <form onSubmit={handleUpdateUser} className="space-y-4 text-[13px]">
          {editError && (
            <div
              role="alert"
              className="p-3 bg-[var(--color-danger-soft)] border border-[var(--color-danger)]/30 rounded-[var(--radius-control)] text-[var(--color-danger)] flex items-center gap-2 text-xs"
            >
              <ExclamationCircleIcon className="w-4 h-4 shrink-0" />
              <span>{editError}</span>
            </div>
          )}

          {editSuccess && (
            <div className="p-3 bg-[var(--color-valid-soft)] border border-[var(--color-valid)]/30 rounded-[var(--radius-control)] text-[var(--color-valid)] flex items-center gap-2 text-xs">
              <CheckCircleIcon className="w-4 h-4 shrink-0" />
              <span>{editSuccess}</span>
            </div>
          )}

          <Input
            id="edit_full_name"
            label="Full Name"
            value={editData.full_name}
            onChange={(e) =>
              setEditData((prev) => ({ ...prev, full_name: e.target.value }))
            }
            required
          />

          <Input
            id="edit_email"
            type="email"
            label="Corporate Email Address"
            value={editData.email}
            onChange={(e) =>
              setEditData((prev) => ({ ...prev, email: e.target.value }))
            }
            required
          />

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <Select
              id="edit_role"
              label="Authorization Role"
              value={editData.role}
              onChange={(e) =>
                setEditData((prev) => ({ ...prev, role: e.target.value }))
              }
              options={[
                { value: "USER", label: "User (Upload & Reconcile)" },
                { value: "ADMIN", label: "Administrator (Full Access)" },
              ]}
            />

            <Select
              id="edit_status"
              label="Account Status"
              value={editData.is_active ? "ACTIVE" : "INACTIVE"}
              disabled={editData.id === currentUser?.id}
              onChange={(e) =>
                setEditData((prev) => ({
                  ...prev,
                  is_active: e.target.value === "ACTIVE",
                }))
              }
              options={[
                { value: "ACTIVE", label: "Active" },
                { value: "INACTIVE", label: "Inactive" },
              ]}
            />
          </div>

          <Input
            id="edit_password"
            type="password"
            label="Reset Password (Opsional)"
            placeholder="Kosongkan jika tidak ingin mengubah password"
            value={editData.password}
            onChange={(e) =>
              setEditData((prev) => ({ ...prev, password: e.target.value }))
            }
            autoComplete="new-password"
          />
        </form>
      </Modal>
    </div>
  );
}
