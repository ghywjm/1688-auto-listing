// API 测试页逻辑
// 用于快速测试后端接口

const { createApp, ref, reactive } = Vue;

function createTestApiApp() {
  return {
    components: { AppSidebar: window.AppSidebar },
    setup() {
      const testResult = ref('');
      const loading = ref(false);

      // 测试用例
      const tests = [
        {
          name: '获取任务列表',
          method: 'GET',
          endpoint: '/tasks',
          body: null,
        },
        {
          name: '获取任务详情',
          method: 'GET',
          endpoint: '/tasks/TEST-001',
          body: null,
        },
        {
          name: '创建任务',
          method: 'POST',
          endpoint: '/tasks',
          body: { task_id: 'TEST-NEW-001' },
        },
        {
          name: '启动工作流',
          method: 'POST',
          endpoint: '/tasks/TEST-001/workflows/start',
          body: null,
        },
        {
          name: '图片审核通过',
          method: 'POST',
          endpoint: '/tasks/TEST-001/images/approve',
          body: null,
        },
      ];

      async function runTest(test) {
        loading.value = true;
        testResult.value = `正在测试: ${test.name}\n${test.method} ${test.endpoint}\n\n`;

        try {
          const options = {
            method: test.method,
            headers: {
              'X-API-Key': window.API.API_KEY,
            },
          };

          if (test.body) {
            options.headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(test.body);
          }

          const response = await fetch(
            `${window.API.BASE_URL}${test.endpoint}`,
            options
          );

          const data = await response.json();

          testResult.value += `状态码: ${response.status}\n\n`;
          testResult.value += `响应:\n${JSON.stringify(data, null, 2)}`;

          if (response.ok) {
            ElementPlus.ElMessage.success('测试成功');
          } else {
            ElementPlus.ElMessage.error('请求失败');
          }
        } catch (error) {
          testResult.value += `错误: ${error.message}`;
          ElementPlus.ElMessage.error(`测试失败: ${error.message}`);
        } finally {
          loading.value = false;
        }
      }

      return {
        tests,
        testResult,
        loading,
        runTest,
      };
    },
    template: `
      <div class="app-shell">
        <app-sidebar active="test-api" />
        <div class="main-area">
          <div class="container">
            <div class="page-title">API 测试</div>
            <div class="page-sub" style="margin-bottom:24px">
              快速测试后端接口连通性和响应
            </div>

            <el-row :gutter="16">
              <el-col :span="12">
                <el-card shadow="never">
                  <template #header><strong>测试用例</strong></template>

                  <div style="display:flex;flex-direction:column;gap:10px">
                    <el-button
                      v-for="test in tests"
                      :key="test.name"
                      @click="runTest(test)"
                      :loading="loading"
                      style="justify-content:flex-start">
                      <span :style="{
                        display: 'inline-block',
                        width: '50px',
                        fontFamily: 'var(--font-mono)',
                        fontSize: '11px',
                        color: test.method === 'GET' ? 'var(--s-green)' : 'var(--s-blue)'
                      }">
                        {{ test.method }}
                      </span>
                      {{ test.name }}
                    </el-button>
                  </div>
                </el-card>
              </el-col>

              <el-col :span="12">
                <el-card shadow="never">
                  <template #header><strong>响应结果</strong></template>

                  <div v-if="testResult" style="font-family:var(--font-mono);font-size:12px;white-space:pre-wrap;color:var(--fg);line-height:1.6">
                    {{ testResult }}
                  </div>
                  <el-empty v-else description="选择左侧测试用例开始测试" :image-size="80" />
                </el-card>
              </el-col>
            </el-row>
          </div>
        </div>
      </div>
    `,
  };
}

// 导出供 HTML 使用
window.createTestApiApp = createTestApiApp;
