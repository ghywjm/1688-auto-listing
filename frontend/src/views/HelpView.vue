<script setup>
function scrollToSection(id) {
  document.getElementById(id)?.scrollIntoView({
    behavior: window.matchMedia("(prefers-reduced-motion: reduce)").matches
      ? "auto"
      : "smooth",
  });
}
</script>
<template>
  <div class="help-view" id="page-top">
    <main class="manual">
      <section class="intro">
        <div>
          <h1>使用教程</h1>
          <p class="intro-copy">
            从商品素材准备到执行、恢复和发布，按实际页面逐步操作。每一章都说明在哪里操作、完成后应看到什么，以及出现问题时如何处理。
          </p>
        </div>
        <aside class="contact-summary">
          <span>客服电话</span><strong>18886004398</strong
          ><small>客服时间 09:00-18:30</small>
        </aside>
      </section>

      <nav class="chapter-nav" aria-label="教程章节">
        <a
          href="#/help#quick-start"
          @click.prevent="scrollToSection('quick-start')"
          >快速开始</a
        >
        <a
          href="#/help#create-and-assets"
          @click.prevent="scrollToSection('create-and-assets')"
          >创建任务与素材</a
        >
        <a
          href="#/help#execution-and-recovery"
          @click.prevent="scrollToSection('execution-and-recovery')"
          >执行与恢复</a
        >
        <a
          href="#/help#operations-and-publish"
          @click.prevent="scrollToSection('operations-and-publish')"
          >运营配置与发布</a
        >
        <a
          href="#/help#support-and-market"
          @click.prevent="scrollToSection('support-and-market')"
          >客服与更多工具</a
        >
      </nav>

      <section class="manual-chapter" id="quick-start">
        <header class="chapter-heading">
          <span class="chapter-index">第 1 章</span>
          <div>
            <h2>快速开始：先理解完整流程</h2>
            <p>
              一次任务由商品输入开始，标题、属性和图片三路能力分别执行，结果汇合后再按创建任务时选择的发布策略继续。
            </p>
          </div>
        </header>
        <div class="workflow-map" aria-label="商品发布流程">
          <div class="workflow-step">
            <b>01</b><strong>准备资料</strong
            ><span>确认名称、类目、颜色及图片素材</span>
          </div>
          <div class="workflow-step">
            <b>02</b><strong>创建任务</strong
            ><span>补齐字段并选择本次发布策略</span>
          </div>
          <div class="workflow-step">
            <b>03</b><strong>三路执行</strong
            ><span>标题、属性、图片分别处理</span>
          </div>
          <div class="workflow-step">
            <b>04</b><strong>检查结果</strong
            ><span>查看状态、事件及待处理事项</span>
          </div>
          <div class="workflow-step">
            <b>05</b><strong>按策略推进</strong
            ><span>确认发布、保留草稿或自动发布</span>
          </div>
        </div>
        <div class="chapter-notes">
          <div class="chapter-note">
            <strong>完成标志</strong>
            <p>
              知道任务当前处于哪一个阶段，并能从页面状态判断下一步应该等待、处理异常还是继续发布。
            </p>
          </div>
          <div class="chapter-note issue">
            <strong>遇到问题</strong>
            <p>
              不要重复创建同一任务。先进入执行工作台查看当前节点和最近事件，再决定是否恢复。
            </p>
          </div>
        </div>
      </section>

      <section class="manual-chapter" id="create-and-assets">
        <header class="chapter-heading">
          <span class="chapter-index">第 2 章</span>
          <div>
            <h2>创建任务与素材：准备商品素材</h2>
            <p>
              创建页用于集中录入商品基础信息、素材和发布策略。素材选中后会立即上传，页面输入完整度用于判断是否具备创建条件。
            </p>
          </div>
        </header>
        <div class="chapter-layout">
          <figure class="screen-figure">
            <img
              src="/help-assets/create-page.png"
              loading="lazy"
              decoding="async"
              alt="创建任务页，包含商品信息、素材槽位、输入完整度和发布策略"
            />
            <figcaption>
              创建页依次填写基础资料、上传素材，在高级设置中选择发布策略；右侧助手可补充或调整任务要求。
            </figcaption>
          </figure>
          <div class="steps">
            <article class="manual-step">
              <div>
                <h3>填写商品名称与目标类目</h3>
                <p>
                  使用买家能理解的商品名称，并选择真实对应的叶子类目。错误类目会影响后续属性
                  Schema。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>补充 SKU 颜色与运营要求</h3>
                <p>
                  颜色按实际销售规格填写；需要保留的卖点、禁用词或图片要求写入补充说明。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>上传必填图片素材</h3>
                <p>
                  点击对应素材卡片选择文件，也可直接将文件拖入卡片。主图与 SKU
                  图为必填，其余素材按需添加，选择后等待上传状态完成。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>选择发布策略并创建任务</h3>
                <p>
                  展开“高级设置”，根据本次业务目的选择“发布前确认”“仅生成草稿”或“自动发布”，核对输入完整度后创建。
                </p>
              </div>
            </article>
          </div>
        </div>
        <div class="chapter-notes">
          <div class="chapter-note">
            <strong>完成标志</strong>
            <p>
              页面不再提示缺少必填输入，素材已有上传结果，发布策略与本次操作目的一致，可以提交创建。
            </p>
          </div>
          <div class="chapter-note issue">
            <strong>遇到问题</strong>
            <p>
              传错图片可在素材列表中直接删除；上传失败可重试或移除。若持续失败，记录文件格式和大小后联系人工客服。
            </p>
          </div>
        </div>
      </section>

      <section class="manual-chapter" id="execution-and-recovery">
        <header class="chapter-heading">
          <span class="chapter-index">第 3 章</span>
          <div>
            <h2>执行与恢复：看清每一路真实状态</h2>
            <p>
              标题、属性与图片三路能力相互独立。工作台展示流式执行节点、每路能力状态和可用恢复动作，不会把等待或失败显示成完成。
            </p>
          </div>
        </header>
        <div class="chapter-layout reverse">
          <figure class="screen-figure">
            <img
              src="/help-assets/workbench-page.png"
              loading="lazy"
              decoding="async"
              alt="执行工作台界面参考，包含能力状态、执行记录和恢复入口"
            />
            <figcaption>
              执行工作台操作示例：按流程查看节点状态，失败时定位具体步骤和原因。
            </figcaption>
          </figure>
          <div class="steps">
            <article class="manual-step">
              <div>
                <h3>查看执行状态与当前节点</h3>
                <p>
                  每个节点显示所属流程和执行状态；已经完成、运行中、等待和失败分别呈现。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>再看三路能力与最近事件</h3>
                <p>
                  核对标题、属性、图片各自的技术状态、尝试次数和最近错误，判断影响范围。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>按页面提示完成人工处理</h3>
                <p>
                  若平台验证、参数补充或发布确认需要人工操作，先完成提示内容，不要连续点击恢复。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>从断点恢复并继续</h3>
                <p>
                  页面提供“从断点继续”或能力级恢复时再执行，系统只继续当前未完成部分。
                </p>
              </div>
            </article>
          </div>
        </div>
        <div class="chapter-notes">
          <div class="chapter-note">
            <strong>完成标志</strong>
            <p>
              三路能力已经得到明确结果，草稿所需字段汇合完成，页面进入与所选发布策略对应的下一阶段。
            </p>
          </div>
          <div class="chapter-note issue">
            <strong>遇到问题</strong>
            <p>
              状态长时间不变化时先刷新读取服务端事实。达到尝试上限或没有恢复入口时停止重复操作并联系客服。
            </p>
          </div>
        </div>
      </section>

      <section class="manual-chapter" id="operations-and-publish">
        <header class="chapter-heading">
          <span class="chapter-index">第 4 章</span>
          <div>
            <h2>运营配置与发布：规则和策略分别核对</h2>
            <p>
              运营配置维护运费模板和价格规则，支持 Excel
              导入导出。发布策略在创建任务时选择，三种模式的后续行为不同。
            </p>
          </div>
        </header>
        <div class="chapter-layout">
          <figure class="screen-figure">
            <img
              src="/help-assets/operations-page.png"
              loading="lazy"
              decoding="async"
              alt="运营配置页，包含运费模板规则、价格规则及 Excel 导入导出"
            />
            <figcaption>
              运营配置真实界面：规则按款式编码维护，导入后应先查看校验结果再保存。
            </figcaption>
          </figure>
          <div class="steps">
            <article class="manual-step">
              <div>
                <h3>维护运费模板规则</h3>
                <p>
                  填写匹配的款式编码和运费模板标识，避免同一款式出现相互冲突的有效规则。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>维护阶梯价格规则</h3>
                <p>
                  按业务价格区间填写对应规则，保存前检查数量边界和价格是否连续、合理。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>导入后先查看校验结果</h3>
                <p>
                  Excel
                  导入只代表文件已处理；存在错误行时按提示修正，不要直接假定整批成功。
                </p>
              </div>
            </article>
            <article class="manual-step">
              <div>
                <h3>核对规则生效范围</h3>
                <p>
                  保存后再次确认款式编码、模板和价格规则的对应关系，避免任务读取到错误配置。
                </p>
              </div>
            </article>
          </div>
        </div>
        <div class="policy-table" aria-label="发布策略说明">
          <div class="policy-row">
            <strong>发布前确认</strong
            ><span
              >选择发布前确认策略时，草稿准备完成后停在确认环节，由操作人员核对草稿、素材和参数并明确同意。</span
            ><b>适合首次使用或重要商品</b>
          </div>
          <div class="policy-row">
            <strong>仅生成草稿</strong
            ><span
              >系统完成草稿组装后停止，不发起正式发布，便于线下检查或后续处理。</span
            ><b>适合集中备稿</b>
          </div>
          <div class="policy-row">
            <strong>自动发布</strong
            ><span
              >选择自动发布时，系统按创建任务时选定的策略继续推进；平台失败或状态未知时仍保留真实错误。</span
            ><b>适合规则稳定的任务</b>
          </div>
        </div>
        <div class="chapter-notes">
          <div class="chapter-note">
            <strong>完成标志</strong>
            <p>
              运营规则保存成功，任务使用的发布策略已确认；发布结果以服务端状态和平台返回为准。
            </p>
          </div>
          <div class="chapter-note issue">
            <strong>遇到问题</strong>
            <p>
              规则校验失败时先修正对应行。发布失败或状态未知时保留原错误，不要把未完成当成成功。
            </p>
          </div>
        </div>
      </section>

      <section class="manual-chapter" id="support-and-market">
        <header class="chapter-heading">
          <span class="chapter-index">第 5 章</span>
          <div>
            <h2>客服与更多工具：在任何页面都能找到</h2>
            <p>
              桌面端入口位于左侧导航和页面右上角；移动端固定在底部。三个入口分别用于查看教程、联系人工客服和返回
              1688 应用市场。
            </p>
          </div>
        </header>
        <div class="support-layout">
          <figure class="screen-figure">
            <img
              src="/help-assets/contact-dialog.png"
              loading="lazy"
              decoding="async"
              alt="联系客服弹层，显示客服电话 18886004398 和客服时间 09:00 到 18:30"
            />
            <figcaption>
              桌面端点击“联系客服”后可查看电话与服务时间。
            </figcaption>
          </figure>
          <figure class="screen-figure phone-figure">
            <img
              src="/help-assets/mobile-support.png"
              loading="lazy"
              decoding="async"
              alt="移动端底部固定的使用教程、联系客服和更多工具入口"
            />
            <figcaption>移动端三个服务入口固定在底部。</figcaption>
          </figure>
        </div>
        <div class="support-actions">
          <div class="support-action">
            <strong>使用教程</strong>
            <p>点击后返回本页，并可通过顶部目录快速定位章节。</p>
          </div>
          <div class="support-action">
            <strong>联系客服</strong>
            <p>
              客服电话 <a href="tel:18886004398">18886004398</a><br />客服时间
              09:00-18:30
            </p>
          </div>
          <div class="support-action">
            <strong>更多工具</strong>
            <p>
              打开
              <a
                href="https://app.1688.com/"
                target="_blank"
                rel="noopener noreferrer"
                >1688 应用市场</a
              >
              查看其他工具。
            </p>
          </div>
        </div>
        <div class="chapter-notes">
          <div class="chapter-note">
            <strong>完成标志</strong>
            <p>
              能够在当前设备上看到三个服务入口，并可打开教程、客服信息和应用市场。
            </p>
          </div>
          <div class="chapter-note issue">
            <strong>遇到问题</strong>
            <p>
              电话无法直接拨打时可手动输入
              18886004398；服务时间外请保留问题截图和任务编号。
            </p>
          </div>
        </div>
        <a
          class="back-top"
          href="#/help#page-top"
          @click.prevent="scrollToSection('page-top')"
          >返回教程顶部</a
        >
      </section>
    </main>
  </div>
</template>
<style src="../assets/styles/help.css"></style>
