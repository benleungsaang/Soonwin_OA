<template>
  <div class="employee-management-container">
    <CommonHeader title="员工管理" />

    <el-card shadow="hover" class="management-card">
      <template #header>
        <div class="card-header">
          <span>员工管理</span>
          <div>
            <el-button class="inactive-employees-button" @click="showInactiveDialog = true" style="margin-right: 10px;">
              已停用员工（{{ inactiveEmployees.length }}）
            </el-button>
            <el-button
              v-if="isAdmin"
              class="device-change-button"
              @click="showDeviceChangeApprovalDialogFunc"
              :icon="Position"
              style="margin-right: 10px;"
            >
              设备更换
            </el-button>

            <el-button
              type="success"
              @click="showRoleManager"
              :icon="Setting"
              style="margin-right: 10px;"
            >
              角色管理
            </el-button>
            <el-button
              v-if="hasEmployeeManagePermission"
              class="button"
              type="primary"
              @click="showCreateDialog = true">
              新增员工
            </el-button>
          </div>
        </div>
      </template>

      <el-table
        :data="visibleEmployees"
        v-loading="loading"
        style="width: 100%"
        stripe
        border
        :header-cell-style="{ 'text-align': 'center' }"
        :cell-style="{ 'text-align': 'center', 'vertical-align': 'middle' }"
        @row-click="showDetails"
        :row-style="{ cursor: 'pointer' }"
      >
        <el-table-column prop="emp_id" label="员工ID" width="120" align="center" header-align="center" />
        <el-table-column prop="name" label="姓名" width="120" align="center" header-align="center" />
        <el-table-column prop="user_role" label="角色" width="100" align="center" header-align="center">
          <template #default="scope">
            <el-tag :style="getRoleStyle(scope.row.user_role)" effect="dark" class="employee-role-tag">
              {{ getRoleText(scope.row.user_role) }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="最后登录时间" width="180" align="center" header-align="center">
          <template #default="scope">
            {{ scope.row.last_login_time ? formatDateTime(scope.row.last_login_time) : '无记录' }}
          </template>
        </el-table-column>
        <el-table-column label="最后登录设备" width="180" align="center" header-align="center">
          <template #default="scope">
            <el-tooltip :content="scope.row.login_device" placement="top" :disabled="!scope.row.login_device || scope.row.login_device.length <= 20">
              <span class="device-text">{{ scope.row.login_device && scope.row.login_device.length > 20 ? scope.row.login_device.substring(0, 20) + '...' : scope.row.login_device || '无设备' }}</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right" align="center" header-align="center">
          <template #default="scope">
            <el-button
              size="small"
              type="primary"
              @click.stop="showDetails(scope.row)"
              :icon="View"
              circle
            />
            <el-button
              size="small"
              type="info"
              @click.stop="showEditDialog(scope.row)"
              :icon="Edit"
              circle
            />
            <template v-if="isTempEmployee(scope.row.emp_id)">
              <!-- 临时员工的操作：替换设备或删除 -->
              <el-button
                size="small"
                type="warning"
                @click.stop="showReplaceDeviceDialogFunc(scope.row)"
                :icon="Position"
                circle
              />
              <el-button
                size="small"
                type="danger"
                @click.stop="deleteEmployee(scope.row)"
                :icon="Delete"
                circle
              />
            </template>
            <template v-else>
              <!-- 正式员工的操作：删除 -->
              <el-button
                size="small"
                type="danger"
                @click.stop="deleteEmployee(scope.row)"
                :icon="Delete"
                circle
              />
              <el-button
                size="small"
                type="primary"
                v-if="scope.row.status === 'pending_approval'"
                @click.stop="activateEmployee(scope.row)"
                :icon="CircleCheck"
                circle
              />
            </template>
          </template>
        </el-table-column>
      </el-table>

      <el-dialog v-model="showInactiveDialog" title="已停用员工" width="min(800px, 95%)">
        <el-table :data="inactiveEmployees" stripe border @row-click="showDetails" :row-style="{ cursor: 'pointer' }">
          <el-table-column prop="emp_id" label="员工ID" min-width="120" />
          <el-table-column prop="name" label="姓名" min-width="120" />
          <el-table-column label="角色" min-width="120">
            <template #default="scope">
              <el-tag :style="getRoleStyle(scope.row.user_role)" effect="dark" class="employee-role-tag">
                {{ getRoleText(scope.row.user_role) }}
              </el-tag>
            </template>
          </el-table-column>
          <el-table-column label="操作" width="150" align="center">
            <template #default="scope">
              <el-button size="small" type="primary" :icon="View" circle aria-label="查看详情" @click.stop="showDetails(scope.row)" />
              <el-button size="small" type="info" :icon="Edit" circle aria-label="编辑员工" @click.stop="showEditDialog(scope.row)" />
              <el-button size="small" type="danger" :icon="Delete" circle aria-label="删除员工" @click.stop="deleteEmployee(scope.row)" />
            </template>
          </el-table-column>
        </el-table>
      </el-dialog>

      <!-- 详情弹窗 -->
      <el-dialog
        v-model="detailDialogVisible"
        title="员工详情"
        width="600px"
        :before-close="closeDetailDialog"
      >
        <el-descriptions v-if="selectedEmployee" :column="1" border>
          <el-descriptions-item label="员工ID">{{ selectedEmployee.emp_id }}</el-descriptions-item>
          <el-descriptions-item label="姓名">{{ selectedEmployee.name }}</el-descriptions-item>
          <el-descriptions-item label="部门">{{ selectedEmployee.dept || '无部门' }}</el-descriptions-item>
          <el-descriptions-item label="角色">
            <el-tag :style="getRoleStyle(selectedEmployee.user_role)" effect="dark" class="employee-role-tag">
              {{ getRoleText(selectedEmployee.user_role) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="getStatusType(selectedEmployee.status)">
              {{ getStatusText(selectedEmployee.status) }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="类型">
            <el-tag v-if="isTempEmployee(selectedEmployee.emp_id)" type="warning">临时</el-tag>
            <el-tag v-else type="success">正式</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="最后登录时间">{{ selectedEmployee.last_login_time ? formatDateTime(selectedEmployee.last_login_time) : '无记录' }}</el-descriptions-item>
          <el-descriptions-item label="登录设备">
            <el-tooltip :content="selectedEmployee.login_device" placement="top" :disabled="!selectedEmployee.login_device || selectedEmployee.login_device.length <= 50">
              <span>{{ selectedEmployee.login_device && selectedEmployee.login_device.length > 50 ? selectedEmployee.login_device.substring(0, 50) + '...' : selectedEmployee.login_device || '无设备' }}</span>
            </el-tooltip>
          </el-descriptions-item>
          <el-descriptions-item label="TOTP密钥">
            <el-tooltip :content="selectedEmployee.totp_secret" placement="top" :disabled="!selectedEmployee.totp_secret || selectedEmployee.totp_secret.length <= 50">
              <span>{{ selectedEmployee.totp_secret && selectedEmployee.totp_secret.length > 50 ? selectedEmployee.totp_secret.substring(0, 50) + '...' : selectedEmployee.totp_secret || '无TOTP密钥' }}</span>
            </el-tooltip>
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ selectedEmployee.create_time ? formatDateTime(selectedEmployee.create_time) : '无记录' }}</el-descriptions-item>
          <el-descriptions-item label="备注信息">{{ selectedEmployee.remarks || '无备注' }}</el-descriptions-item>
        </el-descriptions>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="closeDetailDialog">关闭</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 新增员工对话框 -->
      <el-dialog v-model="showCreateDialog" title="新增员工" width="500px" @open="setDefaultCreateRole">
        <el-form :model="newEmployee" :rules="employeeRules" ref="employeeFormRef" label-width="100px">
          <el-form-item label="员工ID" prop="emp_id">
            <el-input v-model="newEmployee.emp_id" placeholder="请输入员工ID" />
          </el-form-item>
          <el-form-item label="姓名" prop="name">
            <el-input v-model="newEmployee.name" placeholder="请输入员工姓名" />
          </el-form-item>
          <el-form-item label="角色" prop="user_role">
            <el-select v-model="newEmployee.user_role" placeholder="请选择角色">
              <el-option
                v-for="role in roles"
                :key="role.role_name"
                :label="role.description || role.role_name"
                :value="role.role_name"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="备注信息">
            <el-input
              v-model="newEmployee.remarks"
              placeholder="请输入备注信息"
              type="textarea"
              :rows="3"
            />
          </el-form-item>
        </el-form>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="showCreateDialog = false">取消</el-button>
            <el-button type="primary" @click="createEmployee">创建</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 编辑员工对话框 -->
      <el-dialog v-model="showEditDialogVisible" title="编辑员工信息" width="500px">
        <el-form :model="editEmployee" :rules="employeeRules" ref="editEmployeeFormRef" label-width="100px">
          <el-form-item label="员工ID" prop="emp_id">
            <el-input v-model="editEmployee.emp_id" placeholder="请输入员工ID" />
          </el-form-item>
          <el-form-item label="姓名" prop="name">
            <el-input v-model="editEmployee.name" placeholder="请输入员工姓名" />
          </el-form-item>
          <el-form-item label="部门" prop="dept">
            <el-input v-model="editEmployee.dept" placeholder="请输入部门" />
          </el-form-item>
          <el-form-item label="角色" prop="user_role">
            <el-select v-model="editEmployee.user_role" placeholder="请选择角色">
              <el-option
                v-for="role in rolesForEdit"
                :key="role.role_name"
                :label="role.description || role.role_name"
                :value="role.role_name"
              />
            </el-select>
          </el-form-item>
          <el-form-item label="状态" prop="status">
            <el-select v-model="editEmployee.status" placeholder="请选择状态">
              <el-option label="待绑定" value="pending_binding" />
              <el-option label="待审批" value="pending_approval" />
              <el-option label="已激活" value="active" />
              <el-option label="已停用" value="inactive" />
            </el-select>
          </el-form-item>
          <el-form-item label="备注信息">
            <el-input
              v-model="editEmployee.remarks"
              placeholder="请输入备注信息"
              type="textarea"
              :rows="3"
            />
          </el-form-item>
          <el-form-item label="最后登录时间">
            <el-input v-model="editEmployee.last_login_time" placeholder="最后登录时间" readonly />
          </el-form-item>
          <el-form-item label="登录设备">
            <el-input v-model="editEmployee.login_device" placeholder="登录设备" readonly />
          </el-form-item>
        </el-form>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="showEditDialogVisible = false">取消</el-button>
            <el-button type="primary" @click="updateEmployee">更新</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 替换设备对话框 -->
      <el-dialog v-model="showReplaceDeviceDialog" title="替换设备ID" width="500px">
        <div v-if="currentEmployee">
          <p>将临时员工 <strong>{{ currentEmployee.name }}</strong> (ID: {{ currentEmployee.emp_id }}) 的设备转移至：</p>
          <el-form label-width="120px" style="margin-top: 20px;">
            <el-form-item label="目标员工ID：">
              <el-input
                v-model="targetEmployeeId"
                placeholder="请输入目标员工ID"
                style="width: 200px;"
              />
              <el-button
                type="primary"
                @click="replaceDeviceId"
                :disabled="!targetEmployeeId"
                style="margin-left: 10px;"
              >
                确认替换
              </el-button>
            </el-form-item>
          </el-form>
          <p style="margin-top: 15px; color: #f56c6c;">
            <el-icon><Warning /></el-icon>
            注意：此操作会将临时员工的设备ID转移到目标员工，并删除该临时员工！
          </p>
        </div>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="showReplaceDeviceDialog = false">取消</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 管理员二维码设备绑定审批 -->
      <el-dialog v-model="showDeviceChangeApprovalDialog" title="设备绑定二维码审批" width="680px" class="binding-dialog" @closed="closeBindingDialog">
        <div class="binding-panel">
          <div class="binding-selector">
            <span>员工</span>
            <el-select v-model="bindingEmpId" filterable placeholder="选择有效员工" class="binding-select">
              <el-option v-for="employee in employees.filter(employee => employee.status === 'active')" :key="employee.emp_id" :label="`${employee.name} (${employee.emp_id})`" :value="employee.emp_id" />
            </el-select>
            <el-button type="primary" @click="generateBindingQr" :loading="bindingGenerating">生成绑定二维码</el-button>
          </div>
          <div v-if="bindingSession" class="qr-section">
            <div class="qr-frame">
              <canvas ref="bindingQrCanvas"></canvas>
              <div v-if="bindingSession.status !== 'waiting_scan'" class="qr-cover">
                <div class="qr-tick" :class="{ success: bindingSession.status === 'approved' }">✓</div>
                <span>{{ bindingStatusText }}</span>
              </div>
            </div>
            <div class="binding-status"><span class="status-dot"></span>{{ bindingStatusText }}</div>
            <p class="binding-hint">{{ bindingHint }}</p>
            <div v-if="bindingSession.status === 'waiting_scan'" class="binding-countdown">二维码剩余 <b>{{ bindingCountdown }}</b></div>
          </div>
          <div v-if="bindingSession && bindingSession.status !== 'waiting_scan'" class="binding-info">
            <div><span>申请员工</span><strong>{{ bindingSession.name }}（{{ bindingSession.emp_id }}）</strong></div>
            <div v-if="bindingSession.device_info"><span>扫码设备</span><strong>{{ displayDeviceInfo(bindingSession.device_info) }}</strong></div>
            <div><span>申请状态</span><strong>{{ bindingStatusText }}</strong></div>
            <div v-if="bindingSession.status === 'pending'" class="binding-actions"><el-button class="reject-button" @click="rejectBindingSession">拒绝</el-button><el-button type="primary" @click="approveBindingSession">批准绑定</el-button></div>
          </div>
          <p class="binding-note">二维码由服务器生成；倒计时基于服务器 expires_at。扫码后二维码将失效，管理员每 2 秒同步真实状态。</p>
        </div>
        <template #footer><el-button @click="showDeviceChangeApprovalDialog = false">关闭</el-button></template>
      </el-dialog>

      <!-- 角色管理对话框 -->
      <el-dialog
        v-model="showRoleDialog"
        title="角色管理（查看与删除角色）"
        width="800px"
        :before-close="closeRoleDialog"
      >
        <div class="role-management">
          <div class="role-header">
            <el-button type="primary" @click="showCreateRoleWithPermissions()">
              <el-icon><Edit /></el-icon>
              添加角色
            </el-button>
          </div>

          <el-table
            :data="roles"
            v-loading="loadingRoles"
            style="width: 100%; margin-top: 20px;"
            stripe
            border
            :header-cell-style="{ 'text-align': 'center' }"
            :cell-style="{ 'text-align': 'center', 'vertical-align': 'middle' }"
          >
            <!-- <el-table-column prop="role_name" label="角色英文" width="150" align="center" header-align="center">
              <template #default="scope">
                {{ scope.row.role_name }}
              </template>
            </el-table-column> -->
            <el-table-column prop="description" label="角色" width="200" align="center" header-align="center">
              <template #default="scope">
                <el-tag
                  :style="getRoleStyle(scope.row.role_name)"
                  effect="dark"
                  class="employee-role-tag"
                >
                  {{ scope.row.description }}（{{scope.row.role_name}}）
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column prop="permissions_count" label="权限数量" width="120" align="center" header-align="center" />
            <el-table-column label="操作" width="200" align="center" header-align="center">
              <template #default="scope">
                <el-button
                  size="small"
                  type="primary"
                  @click="showEditRoleDialog(scope.row)"
                  :icon="Edit"
                  circle
                />
                <el-button
                  size="small"
                  type="danger"
                  @click="deleteRole(scope.row)"
                  :icon="Delete"
                  circle
                />
              </template>
            </el-table-column>
          </el-table>
        </div>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="closeRoleDialog">关闭</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 添加角色对话框 -->
      <el-dialog v-model="showCreateRoleDialog" title="添加角色" width="500px">
        <el-form :model="newRole" ref="roleFormRef" label-width="100px">
          <el-form-item label="角色中文" prop="description" :rules="[{ required: true, message: '请输入角色中文名称', trigger: 'blur' }]">
            <el-input v-model="newRole.role_name" placeholder="请输入角色名称，如：业务专员、运营专员、跟单专员、美工专员等" />
          </el-form-item>
          <el-form-item label="角色英文" prop="role_name" :rules="[{ required: true, message: '请输入角色英文名称', trigger: 'blur' }]">
            <el-input v-model="newRole.role_name" placeholder="请输入角色名称，如：sales、ops、order、design等" />
          </el-form-item>
        </el-form>
        <template #footer>
          <span class="dialog-footer">
            <el-button @click="showCreateRoleDialog = false">取消</el-button>
            <el-button type="primary" @click="createRole">创建</el-button>
          </span>
        </template>
      </el-dialog>

      <!-- 统一角色管理对话框 -->
      <el-dialog
        v-model="showRoleManagementDialog"
        :title="isEditingRole ? '编辑角色' : '创建角色'"
        width="900px"
        :before-close="() => { showRoleManagementDialog = false; }"
      >
        <el-form :model="currentRole" label-width="100px">
          <el-form-item label="角色名字" required>
            <el-input
              v-model="currentRole.description"
              placeholder="请输入角色名字，如：运营专员、跟单专员、美工专员..."
              :rows="2"
            />
          </el-form-item>
          <el-form-item label="角色英文" required>
            <el-input
              v-model="currentRole.role_name"
              :placeholder="isEditingRole ? '角色名称不可修改' : '请输入角色英文，如：ops、order、design...'"
            />
          </el-form-item>
        </el-form>

        <!-- 权限选择区域 -->
        <div class="permissions-section" style="margin-top: 20px;">
          <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px;">
            <h4>权限配置</h4>
            <el-button size="small" @click="selectAllPermissions">【{{ allBtnText }}】所有权限</el-button>
          </div>
          <el-table
            :data="allPermissions"
            v-loading="loadingAllPermissions"
            style="width: 100%; margin-top: 10px;"
            border
            :header-cell-style="{ 'text-align': 'center' }"
            :cell-style="{ 'text-align': 'center', 'vertical-align': 'middle' }"
            max-height="500px"
            scrollbar-always-on
          >
            <el-table-column prop="route_label" label="路由名称" width="200" align="center" header-align="center" />
            <el-table-column label="拥有权限" width="120" align="center" header-align="center">
              <template #default="scope">
                <el-checkbox v-model="scope.row.is_active" @change="handlePermissionChange(scope.row)" />
              </template>
            </el-table-column>
          </el-table>
        </div>

        <template #footer>
          <span class="dialog-footer">
            <el-button @click="showRoleManagementDialog = false">取消</el-button>
            <el-button
              type="primary"
              @click="isEditingRole ? updateRole() : createRole()"
            >
              {{ isEditingRole ? '更新' : '创建' }}
            </el-button>
          </span>
        </template>
      </el-dialog>
    </el-card>
  </div>
</template>

<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, computed, nextTick } from 'vue';
import { bindingStatusText as bindingStatusTextLabels, formatBindingCountdown, isTerminalBindingStatus, secondsToExpiry, type BindingStatus } from '@/utils/deviceBindingState';
import { useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import { Warning, View, Edit, Delete, Position, CircleCheck, Setting } from '@element-plus/icons-vue';
import request from '@/utils/request';
import { Employee } from '@/types';
import CommonHeader from '@/components/CommonHeader.vue';
import { getCurrentUserRole, hasModulePermission, ModuleNames } from '@/utils/authUtils';

// 路由实例
const router = useRouter();

// 用于存储原始员工ID
let originalEmpId = '';

// 检查当前用户是否为管理员
const isAdmin = computed(() => {
  const userRole = getCurrentUserRole();
  return userRole === 'admin';
});

// ========== 权限判断计算属性 ==========
const hasEmployeeManagePermission = computed(() => {
  return hasModulePermission(ModuleNames.EMPLOYEE_MANAGE, 'edit');
});

// 员工数据
const employees = ref<Employee[]>([]);
const visibleEmployees = computed(() => employees.value.filter(employee => employee.status !== 'inactive'));
const inactiveEmployees = computed(() => employees.value.filter(employee => employee.status === 'inactive'));
const showInactiveDialog = ref(false);
const loading = ref(false);
const showCreateDialog = ref(false);
const showEditDialogVisible = ref(false);
const showDeviceDialog = ref(false);
const showReplaceDeviceDialog = ref(false); // 设备替换对话框
const showDeviceChangeApprovalDialog = ref(false); // 设备更换申请审批对话框
const detailDialogVisible = ref(false); // 详情对话框
const devices = ref<any[]>([]);
const currentEmployee = ref<Employee | null>(null);
const targetEmployeeId = ref(''); // 目标员工ID
const selectedEmployee = ref<Employee | null>(null); // 选中的员工（用于详情）
const deviceChangeRequests = ref<any[]>([]); // 设备更换申请列表
const loadingDeviceChangeRequests = ref(false); // 加载设备更换申请的加载状态



// 角色管理相关数据
const showRoleDialog = ref(false);
const roles = ref<any[]>([]);
const loadingRoles = ref(false);

// 编辑员工时的角色列表（独立于角色管理的角色列表）
const rolesForEdit = ref<any[]>([]);

// 角色映射，用于显示角色描述
const roleMap = ref<{[key: string]: string}>({});

const roleFormRef = ref();
const showCreateRoleDialog = ref(false);

// 统一角色管理对话框相关数据
const showRoleManagementDialog = ref(false);
const isEditingRole = ref(false); // 标记是创建还是编辑模式
const currentRole = ref({
  role_name: '',
  description: ''
});
const allPermissions = ref<any[]>([]); // 所有权限列表
const selectedPermissions = ref<any[]>([]); // 与allPermissions同步的权限
const loadingAllPermissions = ref(false);
const allBtnText = ref('全选'); // 全选角色权限按钮

const newEmployee = ref({
  name: '',
  emp_id: '',
  dept: 'Soonwin Overseas Dept.',
  user_role: '' as string,
  remarks: ''
});

// 添加newRole响应式变量
const newRole = ref({
  role_name: '',
  description: ''
});
const editEmployee = ref({
  emp_id: '',
  name: '',
  dept: '',
  user_role: 'user' as 'user' | 'admin' | 'sales',
  status: 'active' as 'active' | 'pending_binding' | 'pending_approval' | 'inactive',
  remarks: '',
  last_login_time: '',
  login_device: ''
});
const newDeviceForm = ref({
          device_id: '',  device_ip: '',
  device_type: 'Mobile',
  device_info: ''
});
const employeeFormRef = ref();
const editEmployeeFormRef = ref();
const deviceFormRef = ref();

// 验证规则
const employeeRules = {
  name: [
    { required: true, message: '请输入员工姓名', trigger: 'blur' }
  ],
  emp_id: [
    { required: true, message: '请输入员工ID', trigger: 'blur' }
  ],
  dept: [
    { required: true, message: '请输入部门', trigger: 'blur' }
  ]
};

// 获取员工列表
const fetchEmployees = async () => {
  loading.value = true;
  try {
    const response: any = await request.get('/api/employees');
    // 确保返回的数据结构正确
    if (response && response.list) {
      employees.value = response.list;
    } else {
      // 如果API返回的是直接的员工数组
      employees.value = response || [];
    }
  } catch (error) {
    ElMessage.error('获取员工列表失败');
    console.error('Error fetching employees:', error);
  } finally {
    loading.value = false;
  }
};

const setDefaultCreateRole = () => {
  newEmployee.value.user_role = roles.value[0]?.role_name || '';
};

// 创建新员工
const createEmployee = async () => {
  try {
    await employeeFormRef.value.validate();
    await request.post('/api/employee', newEmployee.value);
    ElMessage.success('员工创建成功');
    showCreateDialog.value = false;
    // 重置表单
    newEmployee.value = {
      name: '',
      emp_id: '',
      dept: 'Soonwin Overseas Dept.',
      user_role: '',
      remarks: ''
    };
    // 刷新员工列表
    fetchEmployees();
  } catch (error) {
    if (error.message) {
      ElMessage.error(error.message);
    } else {
      ElMessage.error('创建员工失败');
    }
  }
};

// 激活员工账号
const activateEmployee = async (employee: Employee) => {
  try {
    await ElMessageBox.confirm(
      `确定要激活员工 ${employee.name}(${employee.emp_id}) 的账号吗？激活后员工可申请绑定TOTP验证器`,
      '确认激活账号',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning'
      }
    );

    // 激活员工账号，状态从"待审批"变为"待绑定"
    await request.put(`/api/employee/${employee.emp_id}`, { status: 'pending_binding' });
    ElMessage.success('员工账号激活成功');
    fetchEmployees(); // 刷新列表
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error('员工账号激活失败');
    }
  }
};

// 删除员工
const deleteEmployee = async (employee: Employee) => {
  try {
    await ElMessageBox.confirm(
      `确定要删除员工 ${employee.name}(${employee.emp_id}) 吗？`,
      '确认删除',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'error'
      }
    );

    // 调用真正的删除API
    await request.delete(`/api/employee/${employee.emp_id}`);
    ElMessage.success('员工删除成功');
    fetchEmployees(); // 刷新列表
  } catch (error) {
    if (error !== 'cancel') {
      ElMessage.error('员工删除失败');
    }
  }
};

// 显示编辑对话框
const showEditDialog = (employee: Employee) => {
  // 复制员工信息到编辑表单
  editEmployee.value = {
    emp_id: employee.emp_id,
    name: employee.name,
    dept: employee.dept || '',
    user_role: employee.user_role as 'user' | 'admin' | 'sales',
    status: employee.status as 'pending_binding' | 'pending_approval' | 'active' | 'inactive',
    remarks: employee.remarks || '',
    last_login_time: employee.last_login_time || '',
    login_device: employee.login_device || ''
  };
  // 深度复制当前角色列表，避免角色管理操作影响编辑对话框
  rolesForEdit.value = JSON.parse(JSON.stringify(roles.value));
  // 保存原始ID用于更新
  originalEmpId = employee.emp_id;
  showEditDialogVisible.value = true;
};

// 更新员工信息
const updateEmployee = async () => {
  try {
    await editEmployeeFormRef.value.validate();

    // 如果员工ID被修改，则需要特殊处理
    if (originalEmpId !== editEmployee.value.emp_id) {
      // 首先更新员工信息（不包括ID）
      await request.put(`/api/employee/${originalEmpId}`, {
        emp_id: editEmployee.value.emp_id,  // 新ID作为数据的一部分
        name: editEmployee.value.name,
        dept: editEmployee.value.dept,
        user_role: editEmployee.value.user_role,
        status: editEmployee.value.status,
        remarks: editEmployee.value.remarks
      });
    } else {
      // ID未修改，正常更新
      await request.put(`/api/employee/${originalEmpId}`, {
        name: editEmployee.value.name,
        dept: editEmployee.value.dept,
        user_role: editEmployee.value.user_role,
        status: editEmployee.value.status,
        remarks: editEmployee.value.remarks
      });
    }

    ElMessage.success('员工信息更新成功');
    showEditDialogVisible.value = false;
    fetchEmployees(); // 刷新列表
  } catch (error) {
    if (error.message) {
      ElMessage.error(error.message);
    } else {
      ElMessage.error('员工信息更新失败');
    }
  }
};

// 获取状态文本
const getStatusText = (status: string) => {
  switch (status) {
    case 'pending_binding': return '待绑定';
    case 'pending_approval': return '待审批';
    case 'active': return '已激活';
    case 'inactive': return '已停用';
    default: return status;
  }
};

// 获取状态类型
const getStatusType = (status: string) => {
  switch (status) {
    case 'pending_binding': return 'warning';
    case 'pending_approval': return 'info';
    case 'active': return 'success';
    case 'inactive': return 'danger';
    default: return 'info';
  }
};

// 返回上一页
const goBack = () => {
  router.go(-1);
};

// 组件挂载时获取数据
onBeforeUnmount(() => { stopBindingTimers(); });

onMounted(async () => {
  // 先获取员工列表
  await fetchEmployees();
  // 获取角色列表
  await fetchRoles();
  // 初始化编辑员工时的角色列表
  rolesForEdit.value = JSON.parse(JSON.stringify(roles.value));
});

// 格式化日期时间
const formatDateTime = (dateString: string) => {
  if (!dateString) return '无记录';
  try {
    const date = new Date(dateString);
    return date.toLocaleString('zh-CN');
  } catch (error) {
    return dateString; // 如果解析失败，返回原始字符串
  }
};

// 检查是否为临时员工
const isTempEmployee = (empId: string) => {
  return empId.startsWith('TEMP_');
};

// 显示设备替换对话框
const showReplaceDeviceDialogFunc = (employee: Employee) => {
  if (!isTempEmployee(employee.emp_id)) {
    ElMessage.warning('只能替换临时员工的设备');
    return;
  }
  currentEmployee.value = employee;
  targetEmployeeId.value = '';
  showReplaceDeviceDialog.value = true;
};

// 替换设备ID
const replaceDeviceId = async () => {
  if (!currentEmployee.value || !targetEmployeeId.value) {
    ElMessage.error('请选择临时员工和目标员工');
    return;
  }

  try {
    await ElMessageBox.confirm(
      `确定要将临时员工 ${currentEmployee.value.name}(${currentEmployee.value.emp_id}) 的设备转移到员工ID为 ${targetEmployeeId.value} 的员工，并删除临时员工吗？`,
      '确认替换设备',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning'
      }
    );

    // 由于request.ts的拦截器会自动处理code=200的情况并返回data部分，
    // 所以这里response将是API返回的data部分
    // 注意：API端点名为replace-device-mac，但实际操作的是device_id字段
    const response: any = await request.post('/api/replace-device-mac', {
      temp_emp_id: currentEmployee.value.emp_id,
      target_emp_id: targetEmployeeId.value
    });

    // 如果请求成功，拦截器会自动处理并返回data部分
    ElMessage.success(`设备ID替换成功：${targetEmployeeId.value}的设备已更新，临时员工已删除`);
    showReplaceDeviceDialog.value = false;
    fetchEmployees(); // 刷新列表
  } catch (error: any) {
    // 检查是否是取消操作
    if (error !== 'cancel') {
      // 错误已经通过拦截器处理，这里不再需要特殊处理
      // 拦截器会自动显示格式化的错误消息
    }
  }
};

// 获取角色文本
const getRoleText = (role: string) => {
  // 使用角色映射中的描述
  return roleMap.value[role] || role;
};

// 所有视图按角色名称共享颜色，排序后分配以避免常见角色的哈希碰撞。
const roleColors = [
  '#2563eb', '#00857f', '#a038b5', '#528000', '#d04e75', '#087ca7',
  '#7652c6', '#00865a', '#b15b1b', '#bd3f9a', '#5b6cce', '#53737c'
];
const getRoleStyle = (role: string) => {
  const roleNames = Array.from(new Set(roles.value.map((item: any) => String(item.role_name)))).sort();
  const index = roleNames.indexOf(role);
  const fallback = Array.from(role || '').reduce((hash, char) => (hash * 31 + char.charCodeAt(0)) >>> 0, 0);
  const color = roleColors[(index >= 0 ? index : fallback) % roleColors.length];
  return { backgroundColor: color, borderColor: color };
};

// 显示详情
const showDetails = (employee: Employee) => {
  selectedEmployee.value = employee;
  detailDialogVisible.value = true;
};

// 关闭详情弹窗
const closeDetailDialog = () => {
  detailDialogVisible.value = false;
  selectedEmployee.value = null;
};

// 二维码会话由服务器保存；轮询只合并状态，绝不丢失前端持有的 token。
const bindingEmpId = ref('');
const bindingSession = ref<any>(null);
const bindingQrCanvas = ref<HTMLCanvasElement | null>(null);
const bindingGenerating = ref(false);
const bindingCountdown = ref('02:00');
let bindingPollTimer: number | undefined;
let bindingCountdownTimer: number | undefined;
let renewingExpiredQr = false;
const bindingStatusText = computed(() => bindingSession.value ? bindingStatusTextMap[bindingSession.value.status as BindingStatus] || '处理中' : '');
const bindingHint = computed(() => ({ waiting_scan:'请员工使用日常打卡手机扫描二维码', scanned:'员工正在手机上确认绑定申请', pending:'员工已提交申请，请现场核实', approved:'新设备已完成绑定', rejected:'可重新生成二维码', expired:'正在生成新的二维码', cancelled:'该二维码已失效' }[bindingSession.value?.status] || ''));
const bindingStatusTextMap = bindingStatusTextLabels;
const stopBindingTimers = () => { if (bindingPollTimer) window.clearInterval(bindingPollTimer); if (bindingCountdownTimer) window.clearInterval(bindingCountdownTimer); bindingPollTimer = undefined; bindingCountdownTimer = undefined; };
const displayDeviceInfo = (value: string) => value.replace('移动设备', '手机').replace(/\//g, ' · ');
const updateBindingCountdown = () => { if (!bindingSession.value || bindingSession.value.status !== 'waiting_scan') return; const seconds = secondsToExpiry(bindingSession.value.expires_at); bindingCountdown.value = formatBindingCountdown(seconds); if (seconds === 0 && !renewingExpiredQr) { renewingExpiredQr = true; window.setTimeout(async () => { if (bindingSession.value?.status === 'waiting_scan') await refreshBindingSession(); if (bindingSession.value?.status === 'expired') await generateBindingQr(); renewingExpiredQr = false; }, 0); } };
const refreshBindingSession = async () => { if (!bindingSession.value?.token) return; try { const state:any = await request.get(`/api/device-binding-sessions/${bindingSession.value.token}/admin-status`); bindingSession.value = { ...bindingSession.value, ...state }; updateBindingCountdown(); if (isTerminalBindingStatus(bindingSession.value.status)) stopBindingTimers(); } catch (error) { console.error('二维码状态轮询失败', error); /* transport failures must not be rendered as expiry */ } };
const startBindingTimers = () => { stopBindingTimers(); updateBindingCountdown(); bindingPollTimer = window.setInterval(refreshBindingSession, 2000); bindingCountdownTimer = window.setInterval(updateBindingCountdown, 1000); };
const generateBindingQr = async () => { if (!bindingEmpId.value) { ElMessage.warning('请选择员工'); return; } bindingGenerating.value = true; try { const created:any = await request.post('/api/device-binding-sessions', { emp_id: bindingEmpId.value }); bindingSession.value = created; const QRCode = (await import('qrcode')).default; await nextTick(); if (bindingQrCanvas.value) await QRCode.toCanvas(bindingQrCanvas.value, `${window.location.origin}${created.binding_url}`, { width: 182, margin: 1 }); startBindingTimers(); } catch (error:any) { ElMessage.error(error.response?.data?.msg || '生成二维码失败'); } finally { bindingGenerating.value = false; } };
const approveBindingSession = async () => { try { await request.post(`/api/device-binding-sessions/${bindingSession.value.token}/approve`); await refreshBindingSession(); await fetchEmployees(); } catch (error:any) { ElMessage.error(error.response?.data?.msg || '批准失败'); } };
const rejectBindingSession = async () => { try { await request.post(`/api/device-binding-sessions/${bindingSession.value.token}/reject`); await refreshBindingSession(); } catch (error:any) { ElMessage.error(error.response?.data?.msg || '拒绝失败'); } };
const closeBindingDialog = () => stopBindingTimers();
const showDeviceChangeApprovalDialogFunc = async () => { showDeviceChangeApprovalDialog.value = true; };

// 显示角色管理对话框
const showRoleManager = async () => {
  // 只有在角色列表为空时才获取数据
  if (!roles.value || roles.value.length === 0) {
    await fetchRoles();
  }
  showRoleDialog.value = true;
};

// 获取角色列表
const fetchRoles = async () => {
  loadingRoles.value = true;
  try {
    // 获取所有角色信息，只返回不重复的role_name和对应的role_description
    const response: any = await request.get('/api/user/permission/roles');
    // 由于request.ts会自动解包data，response直接就是数据数组
    if (response && Array.isArray(response)) {
      // 创建角色列表
      roles.value = response.map((role: any) => ({
        role_name: role.role_name,
        description: role.role_description,
        permissions_count: role.permissions_count || 0  // 从响应中获取权限计数
      }));

      // 更新角色映射
      const newRoleMap: {[key: string]: string} = {};
      response.forEach((role: any) => {
        newRoleMap[role.role_name] = role.role_description || role.role_name;
      });
      roleMap.value = newRoleMap;
    }
  } catch (error) {
    console.error('获取角色列表失败:', error);
    // 如果API调用失败，使用默认值
    roles.value = [
      { role_name: 'admin', description: '系统管理员', permissions_count: '全部' },
      { role_name: 'sales', description: '业务员', permissions_count: 0 },
      { role_name: 'user', description: '普通用户', permissions_count: 0 }
    ];

    // 更新角色映射为默认值
    roleMap.value = {
      'admin': '管理员',
      'sales': '业务员',
      'user': '普通用户'
    };
  } finally {
    loadingRoles.value = false;
    if (showCreateDialog.value && !newEmployee.value.user_role) setDefaultCreateRole();
  }
};


// 获取角色权限数量
const getRolePermissionsCount = async (roleName: string) => {
  try {
    const response: any = await request.get('/api/user/permission/role-permissions', { params: { role_name: roleName } });
    // 由于request.ts会自动解包data，response直接就是权限数组
    if (response && Array.isArray(response)) {
      return response.length;
    }
    return 0;
  } catch (error) {
    console.error(`获取角色 ${roleName} 权限数量失败:`, error);
    return 0;
  }
};

// 显示统一角色管理对话框（创建新角色）
const showCreateRoleWithPermissions = async () => {
  isEditingRole.value = false;
  currentRole.value = {
    role_name: '',
    description: ''
  };

  // 加载所有权限（用于新角色）
  await loadAllPermissionsForRole();

  showRoleManagementDialog.value = true;
};

// 创建角色
const createRole = async () => {
        // 如果是编辑模式，只更新描述和权限
        if (isEditingRole.value) {
            if (!currentRole.value.role_name || currentRole.value.role_name.length < 2) {
                ElMessage.error('角色英文名称长度至少为2个字符');
                return;
            }

            // 更新角色描述
            await request.post('/api/user/permission/update-role-description', {
                role_name: currentRole.value.role_name,
                role_description: currentRole.value.description || `${currentRole.value.role_name}角色`
            });
        } else {
            // 验证角色名称
            if (!currentRole.value.role_name || currentRole.value.role_name.length < 2) {
                ElMessage.error('角色英文名称长度至少为2个字符');
                return;
            }

            // 创建新角色（通过更新角色描述来创建）
            await request.post('/api/user/permission/update-role-description', {
                role_name: currentRole.value.role_name,
                role_description: currentRole.value.description || `${currentRole.value.role_name}角色`
            });
        }

        // 更新角色权限
        const selectedRouteNames = allPermissions.value
            .filter(perm => perm.is_active)  // 只选择已激活的权限
            .map(perm => perm.route_name);
        await request.post('/api/user/permission/update-role-permissions', {
            role_name: currentRole.value.role_name,
            permissions: selectedRouteNames
        });

        showRoleManagementDialog.value = false;
        fetchRoles();
};



// 显示编辑角色对话框

const showEditRoleDialog = async (role: any) => {

  // if (role.role_name === 'admin' || role.role_name === 'sales' || role.role_name === 'user') {

  //   ElMessage.warning('系统内置角色不能编辑');

  //   return;

  // }



  isEditingRole.value = true;

  currentRole.value = { ...role };



  // 加载所有权限并设置当前角色的权限

  await loadAllPermissionsForRole(role.role_name);



  showRoleManagementDialog.value = true;

};
// 编辑角色（重定向到权限管理界面并预设角色）
const editRole = async (roleName: string) => {
  // 关闭角色管理对话框
  showRoleDialog.value = false;
  // 短暂延迟以确保对话框关闭，然后显示权限管理对话框并预设角色
  setTimeout(() => {

  }, 100);
};

// 加载所有权限并设置当前角色的权限
const loadAllPermissionsForRole = async (roleName?: string) => {
  loadingAllPermissions.value = true;
  try {
    let permissionsData = [];

    // 获取所有可用的路由权限
    const allRoutesResponse: any = await request.get('/api/user/permission/all-routes');
    const allRoutes = allRoutesResponse || [];

    if (roleName) {
      // 获取指定角色的权限
      const response: any = await request.get('/api/user/permission/role-permissions', {
        params: { role_name: roleName }
      });

      if (response && Array.isArray(response)) {
        // 格式化权限数据，标记角色已有的权限
        permissionsData = allRoutes.map((route: any) => {
          const hasPermission = response.includes(route.route_name);
          return {
            route_name: route.route_name,
            route_label: route.route_label,
            is_active: hasPermission
          };
        });
      }
    } else {
      // 如果没有指定角色，初始化所有权限为未选择状态
      permissionsData = allRoutes.map((route: any) => ({
        route_name: route.route_name,
        route_label: route.route_label,
        is_active: false  // 默认未选择
      }));
    }

    // 设置所有权限和选中权限
    allPermissions.value = [...permissionsData];
    selectedPermissions.value = [...permissionsData]; // 包含所有权限
    updateAllBtnText(); // 更新按钮文本

  }
  finally {
    loadingAllPermissions.value = false;
  }
};

// 为单个模块设置所有权限
    const setModuleAllPermissions = (module: any, checked: boolean) => {
        // 对于路由权限，只需设置is_active属性
        module.is_active = checked;
        updateAllBtnText(); // 更新按钮文本
    };

    // 处理权限状态变化
    const handlePermissionChange = (permission: any) => {
        // 由于allPermissions现在用于UI显示，只需确保UI更新即可
        // selectedPermissions用于收集所有权限，但仅在更新时筛选激活的权限
        updateAllBtnText(); // 更新按钮文本
    };

    const selectAllPermissions = () => {
        // 获取按钮当前状态（全选还是取消全选）
        const allSelected = allPermissions.value.length > 0 &&
                          allPermissions.value.every(perm => perm.is_active);

        if (!allSelected) {
            // 全选 - 更新allPermissions中所有权限的is_active为true
            allPermissions.value.forEach(permission => {
                permission.is_active = true;
            });
            // 同步更新selectedPermissions
            selectedPermissions.value.forEach(permission => {
                permission.is_active = true;
            });
        } else {
            // 取消全选 - 更新allPermissions中所有权限的is_active为false
            allPermissions.value.forEach(permission => {
                permission.is_active = false;
            });
            // 同步更新selectedPermissions
            selectedPermissions.value.forEach(permission => {
                permission.is_active = false;
            });
        }
        updateAllBtnText(); // 更新按钮文本
    };

    const updateAllBtnText = () => {
        const allSelected = allPermissions.value.length > 0 &&
                          allPermissions.value.every(perm => perm.is_active);
        allBtnText.value = allSelected ? '取消全选' : '全选';
    };
// 更新角色权限
    const updateRole = async () => {
      try {
        if (!currentRole.value.role_name || currentRole.value.role_name.length < 2) {
          ElMessage.error('角色名至少需要2个字符');
          return;
        }

        // 更新角色描述
        await request.post('/api/user/permission/update-role-description', {
          role_name: currentRole.value.role_name,
          role_description: currentRole.value.description || `${currentRole.value.role_name}角色`
        });

        // 更新角色权限
        const selectedRouteNames = allPermissions.value
            .filter(perm => perm.is_active)  // 只选择已激活的权限
            .map(perm => perm.route_name);
        await request.post('/api/user/permission/update-role-permissions', {
          role_name: currentRole.value.role_name,
          permissions: selectedRouteNames
        });
    ElMessage.success('角色更新成功');
    showRoleManagementDialog.value = false;

    // 重新加载角色列表
    await fetchRoles();
    // 更新编辑员工时使用的角色列表
    rolesForEdit.value = JSON.parse(JSON.stringify(roles.value));
  } catch (error: any) {
    if (error.message) {
      ElMessage.error(error.message);
    } else {
      ElMessage.error('更新角色失败');
    }
  }
};

// 删除角色
const deleteRole = async (role: any) => {

  try {
    await ElMessageBox.confirm(
      `确定要删除角色 ${role.role_name} 吗？此操作将同时删除该角色的所有权限配置！`,
      '警告',
      {
        confirmButtonText: '确定',
        cancelButtonText: '取消',
        type: 'warning',
      }
    );

    // 调用后端删除角色API
    await request.post('/api/user/permission/delete-role', {
      role_name: role.role_name
    });

    await fetchRoles();
    // 更新编辑员工时使用的角色列表
    rolesForEdit.value = JSON.parse(JSON.stringify(roles.value));
    ElMessage.success('角色删除成功');
  } catch (error: any) {
    if (error?.message?.includes('用户')) {
      ElMessage.error(error.message || '删除失败：角色下有用户');
    } else if (error?.message !== '取消' && error !== 'cancel') {
      ElMessage.error(error.message || '删除角色失败');
    }
    console.log('取消删除或删除失败:', error);
  }
};

// 关闭角色管理对话框
const closeRoleDialog = () => {
  showRoleDialog.value = false;
};
</script>

<style scoped>
.inactive-employees-button { --el-button-bg-color: #4b5563; --el-button-border-color: #4b5563; --el-button-text-color: #fff; --el-button-hover-bg-color: #626d7b; --el-button-hover-border-color: #626d7b; --el-button-hover-text-color: #fff; --el-button-active-bg-color: #374151; --el-button-active-border-color: #374151; --el-button-active-text-color: #fff; }
.device-change-button { --el-button-bg-color: #d38900; --el-button-border-color: #d38900; --el-button-text-color: #fff; --el-button-hover-bg-color: #f0c879; --el-button-hover-border-color: #f0c879; --el-button-hover-text-color: #fff; --el-button-active-bg-color: #d7a446; --el-button-active-border-color: #d7a446; --el-button-active-text-color: #fff; }

.employee-management-container {
  padding: 20px;
  background-color: #f5f7fa;
  min-height: 100vh;
}

.management-card {
  margin-top: 20px;
}

.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
}

.employee-role-tag {
  color: #fff;
}

.device-text {
  display: inline-block;
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  vertical-align: middle;
}

.no-data {
  text-align: center;
  padding: 40px 0;
}



.binding-panel{padding:4px 4px 0}.binding-selector{display:flex;align-items:center;gap:12px;flex-wrap:wrap}.binding-selector>span{font-size:14px;color:#687386}.binding-select{width:220px}.qr-section{text-align:center;padding:24px 0 16px}.qr-frame{width:212px;height:212px;padding:15px;border:1px solid #edf1f5;border-radius:14px;background:#fff;margin:auto;position:relative;box-shadow:0 3px 18px #182c4510}.qr-frame canvas{width:100%!important;height:100%!important}.qr-cover{position:absolute;inset:0;border-radius:14px;background:rgba(255,255,255,.84);display:flex;align-items:center;justify-content:center;flex-direction:column;gap:8px;color:#3479e6;font-size:13px;font-weight:600}.qr-tick{height:58px;width:58px;border-radius:50%;display:grid;place-items:center;background:#3479e6;color:#fff;font-size:34px}.qr-tick.success{background:#16a36b}.binding-status{display:flex;justify-content:center;align-items:center;gap:8px;font-weight:700;margin-top:17px}.status-dot{width:9px;height:9px;border-radius:50%;background:#3988f6}.binding-hint{color:#8993a3;font-size:13px;margin:9px 0}.binding-countdown{color:#6c7788;font-size:13px;margin:12px 0}.binding-countdown b{color:#e28b35;font-variant-numeric:tabular-nums}.binding-info{background:#f6f8fc;border-radius:10px;padding:12px 18px;margin-top:8px;font-size:14px}.binding-info>div:not(.binding-actions){display:flex;justify-content:space-between;gap:15px;margin:9px 0}.binding-info span{color:#7c8797}.binding-info strong{text-align:right}.binding-actions{display:flex;gap:12px;margin-top:16px}.binding-actions .el-button{flex:1}.reject-button{color:#e05252;border-color:#f0c9c9}.binding-note{font-size:12px;color:#8a95a6;line-height:1.7;margin:18px 0 0}@media(max-width:600px){.binding-select{width:100%}.binding-selector .el-button{width:100%}}
</style>