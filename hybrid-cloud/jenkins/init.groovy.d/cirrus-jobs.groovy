// Creates the two Cirrus jobs when Jenkins starts. Existing jobs are kept.
import hudson.model.*
import hudson.plugins.git.*
import jenkins.model.Jenkins
import org.jenkinsci.plugins.workflow.cps.CpsScmFlowDefinition
import org.jenkinsci.plugins.workflow.job.WorkflowJob

def repo = System.getenv('CIRRUS_REPO') ?: 'https://github.com/christinaxavier/hybrid-cloud-project.git'
def branch = System.getenv('CIRRUS_BRANCH') ?: 'main'
def jenkins = Jenkins.get()

// Jenkins only learns a pipeline's parameters after its first run, so declare them here too.
def common = { providers -> [
    new ChoiceParameterDefinition('PROVIDER', providers as String[], 'Where to deploy'),
    new StringParameterDefinition('DEPLOY_ID', 'manual', 'Set by the dashboard'),
    new TextParameterDefinition('RULES_JSON', '[]', 'Firewall rules, set by the dashboard'),
] }

def create = { name, script, parameters ->
    if (jenkins.getItem(name)) return
    def job = jenkins.createProject(WorkflowJob, name)
    def scm = new GitSCM([new UserRemoteConfig(repo, null, null, null)],
                         [new BranchSpec("*/${branch}")], null, null, [])
    job.definition = new CpsScmFlowDefinition(scm, "hybrid-cloud/${script}")
    job.addProperty(new ParametersDefinitionProperty(parameters))
    job.save()
    println "Cirrus: created job ${name}"
}

create('cirrus-deploy', 'Jenkinsfile',
    common(['virtualbox', 'hyperv', 'ec2', 'lambda']) +
    [new ChoiceParameterDefinition('RUNTIME', ['docker', 'k3s'] as String[], 'Private cloud only')])
create('cirrus-firewall', 'Jenkinsfile.firewall', common(['virtualbox', 'hyperv', 'ec2']))
